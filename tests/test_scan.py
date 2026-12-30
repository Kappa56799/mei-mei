"""Ranking, alert decisions and saved price history."""

import json
from dataclasses import replace
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from meimei.models import Availability, Category, Offer, RamTier, Retailer
from meimei.scan import fakes, ranking, scanner, sellers, settings, state
from meimei.scan.targets import Thresholds
from meimei.stores import fx
from meimei.stores.fetch import Catalog

RAM, GPU, CPU = Category.RAM, Category.GPU, Category.CPU
RATE = fx.parse('<Cube time="2026-12-09"><Cube currency="GBP" rate="0.8"/></Cube>')
FIXTURE = Path(__file__).parent / "fixtures" / "scan_report.json"


def offer(retailer, price, **changes):
    fields = {
        "id": "1",
        "title": "Test part DDR5 6000MHz CL30",
        "url": "https://example.com/product",
        "price": price,
        "stock": Availability.IN_STOCK,
        "retailer": retailer,
        **changes,
    }
    return Offer(**fields)


class AlertTests(unittest.TestCase):
    def test_cpu_models_have_separate_euro_targets_and_watch_rows(self):
        thresholds = Thresholds.default()
        for model, target in (("9850X3D", 35_000), ("9800X3D", 30_000)):
            listing = offer(
                Retailer.AMAZON_ES,
                target - 1,
                title=f"AMD Ryzen 7 {model}",
                cpu_model=model,
            )
            self.assertEqual(thresholds.target(Category.CPU, listing), target)
            best = ranking.BestListings(thresholds)
            observation = best.consider(
                Category.CPU, listing, thresholds.target(Category.CPU, listing), None
            )
            self.assertEqual(observation, ranking.Priced(target - 1, False))
            self.assertEqual(
                best.all[(ranking.CPU_WATCH_PREFIX, model)][0]["watch"], f"Ryzen 7 {model}"
            )

    def test_targets_distinguish_delivered_from_checkout_prices(self):
        limits = Thresholds.default()
        gpu = offer(Retailer.PARADIGIT, 84_005)
        target = limits.target(GPU, gpu)
        self.assertEqual(target, 85_000)
        self.assertEqual(
            ranking.under(ranking.observe(gpu, None), target), ranking.ABOVE_OR_UNAVAILABLE
        )
        gpu.price = 84_004
        self.assertEqual(
            ranking.under(ranking.observe(gpu, None), target), ranking.Priced(84_999, True)
        )
        uk = offer(Retailer.OVERCLOCKERS, 60_000)
        self.assertEqual(ranking.observe(uk, None), ranking.UNKNOWN)
        self.assertEqual(ranking.observe(uk, RATE), ranking.Priced(75_000, False))
        for size, target in [(16, 15_000), (32, 30_000), (64, 60_000)]:
            ram = offer(Retailer.MEMORYC, target, ram_gb=size)
            self.assertEqual(limits.target(RAM, ram), target)
            self.assertEqual(
                ranking.under(ranking.observe(ram, None), target), ranking.ABOVE_OR_UNAVAILABLE
            )
        self.assertIsNone(limits.target(RAM, offer(Retailer.MEMORYC, 1, ram_gb=8)))

    def test_amazon_is_compared_above_target_and_unavailable_offers_are_not(self):
        amazon = offer(Retailer.AMAZON_IE, 86_000, stock=Availability.UNKNOWN)
        unavailable = offer(Retailer.AMAZON_DE, 70_000, stock=Availability.UNAVAILABLE)
        uk = offer(Retailer.AMAZON_UK, 69_600)
        other = offer(Retailer.PARADIGIT, 84_105)
        best = ranking.BestListings(Thresholds.default())
        for listing in (unavailable, other, uk, amazon):
            self.assertEqual(
                best.consider(GPU, listing, 85_000, RATE), ranking.ABOVE_OR_UNAVAILABLE
            )
        self.assertEqual(best.all[ranking.GPU_WATCH][0]["retailer"], "Paradigit")
        self.assertEqual(best.other[ranking.GPU_WATCH][0]["retailer"], "Paradigit")
        deal = best.amazon[ranking.GPU_WATCH][0]
        self.assertEqual((deal["retailer"], deal["cents"]), ("Amazon IE", 86_000))
        self.assertFalse(deal["delivered"])

    def test_eight_gb_is_compared_without_enabling_alerts(self):
        thresholds = Thresholds.default()
        listing = offer(Retailer.AMAZON_DE, 12_000, ram_gb=8)
        best = ranking.BestListings(thresholds)
        self.assertEqual(
            best.consider(RAM, listing, thresholds.target(RAM, listing), None),
            ranking.ABOVE_OR_UNAVAILABLE,
        )
        self.assertEqual(best.amazon[(8, RamTier.GOOD)][0]["cents"], 12_000)
        self.assertEqual(
            best.watch_labels(),
            ["RX 9070 XT", "RTX 5080", "RTX 5070 Ti", "Ryzen 7 9850X3D", "Ryzen 7 9800X3D"]
            + [
                f"{size} GB DDR5 · {tier}"
                for size in (8, 16, 24, 32, 48, 64, 96)
                for tier in ("Good", "Mid")
            ],
        )

    def test_failed_amazon_checks_only_fill_missing_comparisons(self):
        snapshots = [state.Snapshot(), state.Snapshot()]
        snapshots[RAM].checked = {Retailer.AMAZON_DE: 100, Retailer.AMAZON_IE: 200}
        snapshots[RAM].offers = [
            offer(Retailer.AMAZON_DE, 10_000, ram_gb=16),
            offer(Retailer.AMAZON_DE, 20_000, ram_gb=32),
            offer(Retailer.AMAZON_IE, 19_000, ram_gb=32),
            offer(Retailer.AMAZON_DE, 8_000, ram_gb=64, stock=Availability.UNAVAILABLE),
        ]
        best = ranking.BestListings(Thresholds.default())
        best.consider(RAM, offer(Retailer.AMAZON_IE, 13_000, ram_gb=16), 15_000, None)
        best.add_amazon_fallbacks(snapshots, [(RAM, Retailer.AMAZON_DE)], None)
        fresh = best.amazon[(16, RamTier.GOOD)][0]
        self.assertEqual((fresh["cents"], fresh.get("cached_at")), (13_000, None))
        cached = best.amazon[(32, RamTier.GOOD)][0]
        self.assertEqual((cached["cents"], cached["cached_at"]), (20_000, 100))
        self.assertNotIn((64, RamTier.GOOD), best.amazon)
        self.assertNotIn((32, RamTier.GOOD), best.all)

    def test_slow_ram_and_fake_listings_are_not_shown_or_alerted(self):
        def ram(name, title, price):
            url = f"https://example.com/{name}"
            return offer(Retailer.AMAZON_DE, price, url=url, title=title, ram_gb=32)

        fake = ram("fake", "DDR5 6000MHz CL30", 1_000)
        slow = ram("slow", "DDR5 4800MHz CL40", 2_000)
        mid = ram("mid", "DDR5 5600MHz CL40", 3_000)
        good = ram("good", "DDR5 6000MHz CL30", 4_000)
        best = ranking.BestListings(Thresholds.default(), {fake.url})
        for listing, alerted in [(fake, False), (slow, False), (mid, True), (good, True)]:
            observation = best.consider(RAM, listing, 30_000, None)
            self.assertEqual(observation != ranking.ABOVE_OR_UNAVAILABLE, alerted)
        self.assertEqual(best.all[(32, RamTier.GOOD)][0]["url"], good.url)
        self.assertEqual(best.all[(32, RamTier.MID)][0]["url"], mid.url)
        self.assertEqual(len(best.all), 2)

    def test_alerts_are_sent_once_and_rearm_after_stock_or_price_changes(self):
        priced = ranking.Priced(70_000, False)
        active = set()

        def broken(_):
            raise RuntimeError("Discord unavailable")

        def unexpected(_):
            raise AssertionError("should not notify")

        with self.assertRaises(RuntimeError):
            ranking.record(active, "key", priced, broken)
        self.assertEqual(active, set())
        self.assertIs(ranking.record(active, "key", priced, lambda _: None), True)
        self.assertIsNone(ranking.record(active, "key", ranking.UNKNOWN, unexpected))
        self.assertIsNone(ranking.record(active, "key", priced, unexpected))
        self.assertIs(
            ranking.record(active, "key", ranking.ABOVE_OR_UNAVAILABLE, unexpected), False
        )
        self.assertIs(ranking.record(active, "key", priced, lambda _: None), True)

    def test_config_with_an_old_ps5_target_loads_and_typos_are_rejected(self):
        config = Thresholds.from_json({"gpu_under_eur": 800, "ps5_pro_under_eur": 750})
        self.assertEqual(config.gpu_under_eur, 800)
        self.assertEqual(config.rtx_5080_under_eur, 1300)
        rtx = offer(Retailer.PARADIGIT, 120_000, title="MSI GeForce RTX 5080 Ventus 3X")
        self.assertEqual(config.target(Category.RTX_5080, rtx), 130_000)
        off = Thresholds.from_json({"rtx_5080_under_eur": None})
        self.assertIsNone(off.target(Category.RTX_5080, rtx))
        ti = offer(Retailer.PARADIGIT, 100_000, title="MSI GeForce RTX 5070 Ti Ventus 3X")
        self.assertEqual(config.target(Category.RTX_5070_TI, ti), 110_000)
        off = Thresholds.from_json({"rtx_5070_ti_under_eur": None})
        self.assertIsNone(off.target(Category.RTX_5070_TI, ti))
        self.assertNotIn("ps5_pro_under_eur", config.to_json())
        for bad in ({"gpu_under": 800}, {"gpu_under_eur": "800"}, {"ram_under_eur": {"16": -1}}):
            with self.assertRaises(ValueError):
                Thresholds.from_json(bad)

    def test_scan_report_matches_the_shape_the_dashboard_reads(self):
        thresholds = Thresholds(850, {16: 150, 32: 300})
        best = ranking.BestListings(thresholds)
        gpu = offer(
            Retailer.PARADIGIT, 84_004, title="Test RX 9070 XT", url="https://example.com/gpu"
        )
        best.consider(GPU, gpu, 85_000, None)
        report = ranking.scan_report(
            thresholds,
            best,
            checked_at=1_796_800_000,
            complete=14,
            partial=1,
            failed=2,
            sent=1,
            notification_failed=False,
            amazon_failed=[],
            amazon_uk_rate_missing=False,
        )
        expected = json.loads(FIXTURE.read_text(encoding="utf-8"))
        expected["targets"]["cpu_under_eur"] = {"9850X3D": 350, "9800X3D": 300}
        expected["comparison_watches"] = best.watch_labels()
        self.assertEqual(report, expected)


class FakePoster:
    channel_id = 1

    def __init__(self):
        self.sent = []
        self.restocks = []
        self.deleted = []
        self.sellers = []

    def notify(self, offer, cents, delivered, target, restock=False, seller=None):
        (self.restocks if restock else self.sent).append((offer.url, cents, target))
        self.sellers.append(seller)

    def delete_message(self, message_id):
        self.deleted.append(message_id)


class ScanTests(unittest.TestCase):
    def setUp(self):
        # No test reads a real Amazon product page.
        lookup = patch.object(sellers.fetch, "seller", return_value=None)
        self.seller_lookup = lookup.start()
        self.addCleanup(lookup.stop)

    def scan(self, stores, poster, scans=1, blocked_sellers=None):
        with TemporaryDirectory() as directory:
            environment = {"XDG_STATE_HOME": directory, "XDG_CONFIG_HOME": directory}
            with (
                patch.dict(os.environ, environment),
                patch.object(scanner, "fetch_all", stores),
                patch.object(scanner.fx, "fetch", side_effect=OSError("offline")),
            ):
                if blocked_sellers:
                    settings.save_blocked_sellers(settings.path_for(1), blocked_sellers)
                for _ in range(scans):
                    scanner.check(3, poster)
                path = Path(directory) / "ram-gpu-watch" / "discord-1.scan.json"
                return json.loads(path.read_text())

    def test_amazon_alerts_name_the_seller_and_blocked_sellers_are_hidden(self):
        cheap = offer(
            Retailer.AMAZON_DE,
            70_000,
            id="B0SCAM0001",
            title="Radeon RX 9070 XT",
            url="https://www.amazon.de/dp/B0SCAM0001",
        )
        pricey = replace(cheap, id="B0REAL0001", price=99_000, url="https://www.amazon.de/dp/R")
        prices = [70_000]

        def stores(pages, *_):
            yield GPU, Retailer.AMAZON_DE, Catalog([replace(cheap, price=prices[-1]), pricey])

        def seller(_, asin):
            return ("A1SCAMMER", "Cheap Cards") if "SCAM" in asin else ("A2SHOP", "Shop")

        self.seller_lookup.side_effect = seller
        poster = FakePoster()
        report = self.scan(stores, poster, scans=2)
        self.assertEqual(poster.sent, [(cheap.url, 70_000, 85_000)])
        self.assertEqual(poster.sellers, [sellers.Seller("A1SCAMMER", "Cheap Cards")])
        # Only the listing that could alert is looked up, and only once at the same price.
        self.seller_lookup.assert_called_once_with(Retailer.AMAZON_DE, "B0SCAM0001")
        self.assertEqual(report["amazon_best"][0]["url"], cheap.url)

        poster = FakePoster()
        report = self.scan(stores, poster, blocked_sellers={"A1SCAMMER": "Cheap Cards"})
        self.assertEqual(poster.sent, [])
        self.assertEqual(report["amazon_best"][0]["url"], pricey.url)
        self.assertEqual(report["blocked_sellers"], 1)

    def test_typed_sellers_hide_the_cheapest_dashboard_listings_too(self):
        def gpu(asin, price):
            url = f"https://www.amazon.fr/dp/{asin}"
            return offer(Retailer.AMAZON_FR, price, id=asin, title="RX 9070 XT", url=url)

        # All above the €850 target, so none of them would alert.
        listings = [gpu("B0SCAM0001", 90_000), gpu("B0SCAM0002", 91_000), gpu("B0REAL0001", 95_000)]
        names = {"B0SCAM0001": "Cheap  CARDS", "B0SCAM0002": "cheap cards", "B0REAL0001": "Shop"}

        def stores(pages, *_):
            yield GPU, Retailer.AMAZON_FR, Catalog(listings)

        self.seller_lookup.side_effect = lambda _, asin: (f"A{asin[-4:]}X", names[asin])
        report = self.scan(stores, FakePoster())
        self.assertEqual(report["amazon_best"][0]["url"], listings[0].url)
        self.assertEqual(self.seller_lookup.call_count, 0)

        key, label = settings.typed_seller("Cheap Cards")
        report = self.scan(stores, FakePoster(), blocked_sellers={key: label})
        self.assertEqual(report["amazon_best"][0]["url"], listings[2].url)
        self.assertEqual(self.seller_lookup.call_count, 3)

    def test_a_failed_seller_lookup_still_alerts(self):
        gpu = offer(Retailer.AMAZON_IE, 70_000, title="Radeon RX 9070 XT")

        def stores(pages, *_):
            yield GPU, Retailer.AMAZON_IE, Catalog([gpu])

        self.seller_lookup.side_effect = OSError("blocked")
        poster = FakePoster()
        self.scan(stores, poster)
        self.assertEqual((len(poster.sent), poster.sellers), (1, [None]))

    def test_seller_lookups_are_limited_per_scan_and_reused(self):
        listings = [
            offer(Retailer.AMAZON_IT, 70_000 + n, id=f"B0CARD{n:04}", title="RX 9070 XT")
            for n in range(sellers.MAX_LOOKUPS + 3)
        ]
        self.seller_lookup.return_value = ("A2SHOP", "Shop")
        with TemporaryDirectory() as directory:
            cache = sellers.Sellers(Path(directory) / "sellers.json")
            found = [cache.find(listing) for listing in listings]
            self.assertEqual(found.count(None), 3)
            cache.save()
            again = sellers.Sellers(Path(directory) / "sellers.json")
            self.assertEqual(again.known(listings[0]), sellers.Seller("A2SHOP", "Shop"))
            self.assertIsNone(again.known(replace(listings[0], price=1)))
        self.assertEqual(self.seller_lookup.call_count, sellers.MAX_LOOKUPS)

    def test_a_scan_alerts_once_and_saves_its_results(self):
        gpu = offer(Retailer.PARADIGIT, 70_000, title="Radeon RX 9070 XT")

        def stores(pages, *_):
            yield GPU, Retailer.PARADIGIT, Catalog([gpu])
            yield GPU, Retailer.AMAZON_IE, RuntimeError("blocked")

        poster = FakePoster()
        with TemporaryDirectory() as directory:
            environment = {"XDG_STATE_HOME": directory, "XDG_CONFIG_HOME": directory}
            with (
                patch.dict(os.environ, environment),
                patch.object(scanner, "fetch_all", stores),
                patch.object(scanner.fx, "fetch", side_effect=OSError("offline")),
            ):
                self.assertEqual(scanner.check(3, poster), 1)
                self.assertEqual(scanner.check(3, poster), 0)
            saved = Path(directory) / "ram-gpu-watch"
            report = json.loads((saved / "discord-1.scan.json").read_text())
            self.assertEqual((report["complete"], report["failed"]), (1, 1))
            self.assertEqual(report["amazon_failed"], ["Amazon IE RX 9070 XT"])
            self.assertEqual(json.loads((saved / "discord-1.json").read_text()), ["RX 9070 XT:1"])
            self.assertEqual(state.load(saved / "prices.json")[GPU].history["1"]["low"], 70_995)
        self.assertEqual(poster.sent, [(gpu.url, 70_995, 85_000)])

    def test_watched_products_alert_each_time_they_come_back_in_stock(self):
        xfx = offer(
            Retailer.AMAZON_IE,
            109_900,
            id="B0GVFW17D8",
            title="XFX Swift AMD Radeon RX 9070XT White",
            url="https://www.amazon.ie/dp/B0GVFW17D8",
        )
        stock = []

        def stores(pages, *_):
            listing = replace(xfx, stock=stock[-1])
            if listing.stock is Availability.UNAVAILABLE:
                listing.price = None
            yield GPU, Retailer.AMAZON_IE, Catalog([listing])

        poster = FakePoster()
        with TemporaryDirectory() as directory:
            environment = {"XDG_STATE_HOME": directory, "XDG_CONFIG_HOME": directory}
            with (
                patch.dict(os.environ, environment),
                patch.object(scanner, "fetch_all", stores),
                patch.object(scanner.fx, "fetch", side_effect=OSError("offline")),
            ):
                for available in (False, True, True, False, True):
                    stock.append(Availability.IN_STOCK if available else Availability.UNAVAILABLE)
                    scanner.check(3, poster)
        # Above the €850 target, so only the back-in-stock alert, once per restock.
        self.assertEqual(poster.sent, [])
        self.assertEqual(poster.restocks, [(xfx.url, 109_900, 85_000)] * 2)

    def test_fake_alert_is_deleted_after_the_next_scan_updates(self):
        gpu = offer(Retailer.PARADIGIT, 70_000, title="Radeon RX 9070 XT")

        def stores(pages, *_):
            yield GPU, Retailer.PARADIGIT, Catalog([gpu])

        poster = FakePoster()
        with TemporaryDirectory() as directory:
            environment = {"XDG_STATE_HOME": directory, "XDG_CONFIG_HOME": directory}
            with patch.dict(os.environ, environment):
                blocked_path = Path(directory) / "ram-gpu-watch" / "discord-1.blocked.json"
                fakes.set_fake(blocked_path, gpu.url, 123, True)
                with (
                    patch.object(scanner, "fetch_all", stores),
                    patch.object(scanner.fx, "fetch", side_effect=OSError("offline")),
                ):
                    scanner.check(3, poster)
                blocked, pending = fakes.read(blocked_path)
        self.assertEqual(blocked, {gpu.url})
        self.assertEqual(pending, {})
        self.assertEqual(poster.deleted, [123])

    def test_fake_marked_during_a_scan_waits_for_the_following_scan(self):
        gpu = offer(Retailer.PARADIGIT, 70_000, title="Radeon RX 9070 XT")
        poster = FakePoster()
        with TemporaryDirectory() as directory:
            environment = {"XDG_STATE_HOME": directory, "XDG_CONFIG_HOME": directory}
            with patch.dict(os.environ, environment):
                blocked_path = Path(directory) / "ram-gpu-watch" / "discord-1.blocked.json"
                marked = False

                def stores(pages, *_):
                    nonlocal marked
                    if not marked:
                        fakes.set_fake(blocked_path, gpu.url, 123, True)
                        marked = True
                    yield GPU, Retailer.PARADIGIT, Catalog([gpu])

                with (
                    patch.object(scanner, "fetch_all", stores),
                    patch.object(scanner.fx, "fetch", side_effect=OSError("offline")),
                ):
                    scanner.check(3, poster)
                    self.assertEqual(poster.deleted, [])
                    scanner.check(3, poster)
        self.assertEqual(poster.deleted, [123])


class StateTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "prices.json"

    def test_refresh_keeps_history_and_other_stores_and_categories(self):
        paradigit, amazon = Retailer.PARADIGIT, Retailer.AMAZON_UK
        state.update(self.path, [(RAM, paradigit, [offer(paradigit, 10000)], True)])
        state.update(self.path, [(GPU, paradigit, [offer(paradigit, 80000)], True)])
        state.update(self.path, [(RAM, amazon, [offer(amazon, 9500)], True)])
        state.update(self.path, [(RAM, paradigit, [offer(paradigit, 12000)], True)])
        snapshots = state.load(self.path)
        ram, gpu = snapshots[RAM], snapshots[GPU]
        self.assertEqual(len(ram.offers), 2)
        self.assertEqual(ram.history["1"]["low"], 10995)
        self.assertEqual(ram.history["1"]["change"], 2000)
        self.assertEqual(ram.history["Amazon UK:1"]["low"], 9500)
        self.assertEqual(gpu.offers[0].delivered, 80995)

    def test_partial_refresh_keeps_cached_rows_and_check_time(self):
        store = Retailer.MEMORYC
        snapshot = state.Snapshot()
        snapshot.checked[store] = 10
        snapshot.offers.append(offer(store, 15000, id="2"))
        snapshot.record(store, [offer(store, 9000)], False)
        self.assertEqual(len(snapshot.offers), 2)
        self.assertEqual(snapshot.checked[store], 10)

    def test_old_files_load_as_paradigit_with_their_history(self):
        self.path.write_text(
            '[{"offers":[{"id":"1","title":"DDR5 2x16GB RAM kit","url":"https://www.paradigit.ie/",'
            '"price":10000,"stock":"InStock"},{"id":"2","title":"DDR5 32GB SO DIMM",'
            '"url":"https://www.amazon.ie/","price":3000,"stock":"InStock","retailer":"AmazonIe",'
            '"ram_gb":32}],"history":{"1":{"low":10995,"last":10995,"change":0}},"updated":10},'
            '{"offers":[],"history":{},"updated":null}]'
        )
        ram = state.load(self.path)[RAM]
        (listing,) = ram.offers
        self.assertEqual(listing.retailer, Retailer.PARADIGIT)
        self.assertEqual(listing.delivered, 10995)
        self.assertEqual(ram.history[listing.history_key]["low"], 10995)
        self.assertEqual(ram.checked[Retailer.PARADIGIT], 10)
        self.assertEqual(listing.ram_gb, 32)

    def test_listings_from_removed_stores_are_dropped(self):
        removed = {**offer(Retailer.PARADIGIT, 100).to_json(), "id": "X", "retailer": "CexIe"}
        section = {
            "offers": [removed, offer(Retailer.PARADIGIT, 100).to_json()],
            "history": {},
            "checked": {"CexIe": 1, "Paradigit": 2},
        }
        self.path.write_text(json.dumps([section]))
        ram = state.load(self.path)[RAM]
        self.assertEqual([item.retailer for item in ram.offers], [Retailer.PARADIGIT])
        self.assertEqual(ram.checked, {Retailer.PARADIGIT: 2})

    def test_extra_sections_are_ignored(self):
        self.path.write_text(
            '[{"offers":[],"history":{"k":{"low":1,"last":2,"change":3}}},'
            '{"offers":[],"history":{"g":{"low":7,"last":8,"change":9}}},'
            '{"offers":[],"history":{}},'
            '{"offers":[{"retailer":"Smyths"}],"history":{}}]'
        )
        snapshots = state.load(self.path)
        ram, gpu = snapshots[RAM], snapshots[GPU]
        self.assertEqual(ram.history["k"]["low"], 1)
        self.assertEqual(gpu.history["g"]["low"], 7)
        self.assertEqual(snapshots[CPU].offers, [])


class ScanSettingsTests(unittest.TestCase):
    def test_settings_are_saved_and_unknown_names_ignored(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            self.assertEqual(settings.read(path), (set(), set()))
            settings.save_blocked_sellers(path, {"A1SCAMMER": "Cheap Cards"})
            settings.save(path, {Retailer.SCAN}, {Category.RTX_5080})
            self.assertEqual(settings.blocked_sellers(path), {"A1SCAMMER": "Cheap Cards"})
            self.assertEqual(settings.read(path), ({Retailer.SCAN}, {Category.RTX_5080}))
            path.write_text(json.dumps({"off_stores": ["CexIe", "Scan"], "off_parts": ["PS5"]}))
            self.assertEqual(settings.read(path), ({Retailer.SCAN}, set()))
        self.assertEqual(
            settings.paused_labels({Retailer.SCAN}, {Category.RTX_5080}), ["Scan UK", "RTX 5080"]
        )

    def test_sellers_can_be_typed_as_an_id_a_link_or_a_name(self):
        link = "https://www.amazon.de/sp?ie=UTF8&seller=a7p7eauwu945g&asin=B0F11KQQF4"
        self.assertEqual(settings.typed_seller(link), ("A7P7EAUWU945G", "A7P7EAUWU945G"))
        shop = "https://www.amazon.it/s?me=A9B1VBHEHY161&marketplaceID=APJ6JRA9NG5V4"
        self.assertEqual(settings.typed_seller(shop)[0], "A9B1VBHEHY161")
        self.assertEqual(settings.typed_seller(" A1REI7L793A0K5 ")[0], "A1REI7L793A0K5")
        self.assertEqual(settings.typed_seller("ALLCAPS"), ("name:allcaps", "ALLCAPS"))
        key, label = settings.typed_seller("  **39SellStreet**  ")
        self.assertEqual((key, label), ("name:39sellstreet", "39SellStreet"))
        blocked = {key: label, "A7P7EAUWU945G": "ProComponentes"}
        self.assertTrue(settings.is_blocked(sellers.Seller("A1X", "39sellstreet"), blocked))
        self.assertTrue(settings.is_blocked(sellers.Seller("A7P7EAUWU945G", "PRO"), blocked))
        self.assertFalse(settings.is_blocked(sellers.Seller("A1X", "Amazon"), blocked))
        self.assertFalse(settings.is_blocked(None, blocked))
        with self.assertRaises(ValueError):
            settings.typed_seller(" ** ")

    def test_stores_and_parts_that_are_off_are_never_fetched(self):
        calls = []

        def fetch(retailer, category, pages):
            calls.append((retailer, category))
            return Catalog([])

        with patch.object(scanner, "fetch", fetch):
            list(scanner.fetch_all(3, {Retailer.SCAN}, {Category.CPU}))
        self.assertNotIn(Retailer.SCAN, {retailer for retailer, _ in calls})
        self.assertNotIn(Category.CPU, {category for _, category in calls})
        self.assertEqual(len(calls), (len(Retailer) - 1) * (len(Category) - 1))

    def test_a_scan_with_everything_off_reports_it_without_failing(self):
        with TemporaryDirectory() as directory:
            environment = {"XDG_STATE_HOME": directory, "XDG_CONFIG_HOME": directory}
            with (
                patch.dict(os.environ, environment),
                patch.object(scanner.fx, "fetch", side_effect=OSError("offline")),
            ):
                settings.save(settings.path_for(1), set(Retailer), set())
                self.assertEqual(scanner.check(3, FakePoster()), 0)
                report = json.loads(
                    (Path(directory) / "ram-gpu-watch" / "discord-1.scan.json").read_text()
                )
        self.assertEqual(report["paused"], [retailer.label for retailer in Retailer])


if __name__ == "__main__":
    unittest.main()
