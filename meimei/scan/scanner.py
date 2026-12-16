"""Running a scan: read every store, post new alerts and save the results."""

import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..models import Availability, Category, Retailer
from ..stores import fx
from ..stores.fetch import fetch, is_watched
from . import fakes, settings, state
from .files import locked, read_json, save_json, save_text, state_dir
from .ranking import BestListings, observe, record, scan_report
from .targets import Thresholds


def log(message):
    print(message, file=sys.stderr, flush=True)


def fetch_all(pages, off_stores=frozenset(), off_parts=frozenset()):
    """Reads every store that's turned on at once. Yields (category, retailer, catalog or error)."""

    def store(retailer):
        results = []
        for category in Category:
            if category in off_parts:
                continue
            try:
                results.append((category, retailer, fetch(retailer, category, pages)))
            except Exception as error:  # one broken store must not stop the scan
                results.append((category, retailer, error))
        return results

    with ThreadPoolExecutor(max_workers=len(Retailer)) as pool:
        stores = [
            pool.submit(store, retailer) for retailer in Retailer if retailer not in off_stores
        ]
        for future in as_completed(stores):
            yield from future.result()


def check(pages, poster):
    """Runs one scan and posts any new alerts. Returns how many were sent."""
    directory = state_dir()
    channel = poster.channel_id
    with locked(directory / f"discord-{channel}.check.lock"):
        scan_started_at = time.time_ns()
        thresholds = Thresholds.load()
        alert_path = directory / f"discord-{channel}.json"
        active = set(read_json(alert_path, []))
        rate_path = directory / "eur-gbp.xml"
        rate = fx.load(rate_path)
        price_path = directory / "prices.json"
        snapshots = state.load(price_path)

        try:
            rate, xml = fx.fetch()
        except Exception as error:  # fall back to the cached rate
            if rate is None:
                log(f"GBP alerts need an ECB exchange rate: {error}")
        else:
            try:
                save_text(rate_path, xml)
            except OSError as error:
                log(f"Could not save ECB rate: {error}")

        try:
            off_stores, off_parts = settings.read(settings.path_for(channel))
        except (OSError, ValueError) as error:
            log(f"Could not read scan settings, so scanning everything: {error}")
            off_stores, off_parts = set(), set()

        catalogs = []
        failed = []
        for category, retailer, result in fetch_all(pages, off_stores, off_parts):
            if isinstance(result, Exception):
                failed.append((category, retailer))
                log(f"{retailer.label} {category.label}: {result}")
            else:
                if result.warning:
                    log(f"{retailer.label} {category.label}: {result.warning}")
                catalogs.append((category, retailer, result))

        sent = 0
        notification_error = None
        blocked_path = directory / f"discord-{channel}.blocked.json"
        blocked_urls, _ = fakes.read(blocked_path)
        best = BestListings(thresholds, blocked_urls)

        def deliver(key, observation, offer, target, restock=False):
            nonlocal sent, notification_error

            def notify(priced):
                if notification_error:
                    raise RuntimeError("Discord delivery paused until the next check")
                poster.notify(offer, priced.cents, priced.delivered, target, restock)

            try:
                changed = record(active, key, observation, notify)
            except Exception as error:
                notification_error = notification_error or error
                return
            if changed is not None:
                save_json(alert_path, sorted(active))
                sent += changed

        for category, _, catalog in catalogs:
            for offer in catalog.offers:
                target = thresholds.target(category, offer)
                observation = best.consider(category, offer, target, rate)
                deliver(f"{category.label}:{offer.history_key}", observation, offer, target)
                if is_watched(category, offer) and offer.url not in blocked_urls:
                    key = f"Back in stock:{category.label}:{offer.history_key}"
                    deliver(key, observe(offer, rate), offer, target, restock=True)

        amazon_failed = sorted(
            (pair for pair in failed if pair[1].is_amazon),
            key=lambda pair: (pair[0], list(Retailer).index(pair[1])),
        )
        best.add_amazon_fallbacks(snapshots, amazon_failed, rate)
        partial = sum(1 for _, _, catalog in catalogs if catalog.warning)
        report = scan_report(
            thresholds,
            best,
            checked_at=int(time.time()),
            complete=len(catalogs) - partial,
            partial=partial,
            failed=len(failed),
            sent=sent,
            notification_failed=notification_error is not None,
            paused=settings.paused_labels(off_stores, off_parts),
            amazon_failed=[
                f"{retailer.label} {category.label}" for category, retailer in amazon_failed
            ],
            amazon_uk_rate_missing=rate is None
            and any(
                retailer is Retailer.AMAZON_UK
                and any(
                    offer.availability is Availability.IN_STOCK and offer.price is not None
                    for offer in catalog.offers
                )
                for _, retailer, catalog in catalogs
            ),
        )
        try:
            save_json(directory / f"discord-{channel}.scan.json", report)
        except OSError as error:
            log(f"Could not save Discord scan summary: {error}")
        if failed and not catalogs:
            raise RuntimeError("none of the stores could be refreshed")
        try:
            state.update(
                price_path,
                [(c, r, catalog.offers, not catalog.warning) for c, r, catalog in catalogs],
            )
        except (OSError, ValueError) as error:
            log(f"Could not save prices: {error}")
        for message_id in fakes.pending_before(blocked_path, scan_started_at):
            try:
                poster.delete_message(message_id)
            except Exception as error:
                log(f"Could not delete fake alert {message_id}: {error}")
            else:
                fakes.deleted(blocked_path, message_id)
        print(f"Alert check finished. {sent} notifications sent.", flush=True)
        if notification_error:
            raise notification_error
        return sent


def watch(pages, interval_seconds, poster):
    """Scans forever."""
    while True:
        started = time.monotonic()
        try:
            check(pages, poster)
        except Exception as error:  # try again at the next interval
            log(f"Alert check failed: {error}")
        time.sleep(max(0, interval_seconds - (time.monotonic() - started)))
