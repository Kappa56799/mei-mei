"""Downloading each store's catalog."""

import gzip
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from http.client import HTTPException

from ..models import CPU_MODELS, RAM_CAPACITIES, Category, Offer, Retailer
from . import amazon, paradigit, retailers
from .text import NoListings

USER_AGENT = "ram-gpu-watch/0.1"
AMAZON_SEARCH_DELAY = 2
# Results pages read for each Amazon RAM and GPU search.
AMAZON_RESULT_PAGES = 3
# Product pages read on every scan as well as the searches. They also get an
# alert whenever they come back in stock, at any price.
WATCHED = {
    Category.GPU: ((Retailer.AMAZON_IE, "B0GVFW17D8"),),  # XFX Swift RX 9070 XT White
}


def is_watched(category, offer):
    return (offer.retailer, offer.id) in WATCHED.get(category, ())


@dataclass
class Catalog:
    offers: list[Offer]
    warning: str | None = None


# Catalog paths per store, for RAM, RX 9070 XT, CPU, RTX 5080 and RTX 5070 Ti. {more} is where
# later pages are asked for, using the store's entry in _LATER_PAGES, and {page} is the page number.
_CATALOGS = {
    Retailer.PARADIGIT: (
        "/components/ram/page/{page}",
        "/components/graphics-cards/page/{page}",
        "/components/processors/page/{page}",
        "/components/graphics-cards/page/{page}",
        "/components/graphics-cards/page/{page}",
    ),
    Retailer.MEMORYC: (
        "/computer-memory/ddr5/c-251{more}?fc=IE",
        "/computer-components/gpu-graphics-cards/c-158{more}?fc=IE",
        "/computer-components/processors/desktop-processors/c-163/amd/b-289{more}?fc=IE",
        "/computer-components/gpu-graphics-cards/c-158{more}?fc=IE",
        "/computer-components/gpu-graphics-cards/c-158{more}?fc=IE",
    ),
    Retailer.CASEKING: (
        "/en/pc-components/memory/ddr5?page={page}",
        "/en/pc-components/graphics-cards/amd/rx-9000/radeon-rx-9070-xt?page={page}",
        "/en/pc-components?q=ryzen+7+x3d&page={page}",
        "/en/pc-components/graphics-cards/nvidia/rtx-5000/geforce-rtx-5080?page={page}",
        "/en/pc-components/graphics-cards/nvidia/rtx-5000/geforce-rtx-5070-ti?page={page}",
    ),
    Retailer.ELARA: (
        "/computer-parts/memory-and-ram/desktop-ram/ddr5{more}",
        "/computer-parts/graphics-and-media-cards/graphics-cards/f/amd-radeon-rx-9070-xt{more}",
        "/computer-parts/cpu-and-processors/processors/f/ryzen-7{more}",
        "/computer-parts/graphics-and-media-cards/graphics-cards/f/nvidia-geforce-rtx-5080{more}",
        "/computer-parts/graphics-and-media-cards/graphics-cards/f/nvidia-geforce-rtx-5070-ti{more}",
    ),
    Retailer.OVERCLOCKERS: (
        "/pc-components/ram-computer-memory/ddr5-ram{more}",
        "/pc-components/graphics-cards/amd-graphics-cards/amd-radeon-rx-9070-xt-graphics-cards{more}",
        "/pc-components/processors{more}",
        "/pc-components/graphics-cards/nvidia-graphics-cards/nvidia-geforce-rtx-5080-graphics-cards{more}",
        "/pc-components/graphics-cards/nvidia-graphics-cards/nvidia-geforce-rtx-5070-ti-graphics-cards{more}",
    ),
    Retailer.SCAN: (
        "/shop/computer-hardware/memory-ram/ddr5-single-dual-channel-ram-memory-kits",
        "/shop/computer-hardware/gpu-amd-gaming/amd-radeon-rx-9070-xt-graphics-cards",
        "/shop/computer-hardware/cpu-amd-desktop/all",
        "/shop/computer-hardware/gpu-nvidia-gaming/geforce-rtx-5080-graphics-cards",
        "/shop/computer-hardware/gpu-nvidia-gaming/geforce-rtx-5070-ti-graphics-cards",
    ),
}
_LATER_PAGES = {
    Retailer.MEMORYC: "/p-{page}",
    Retailer.ELARA: "?page={page}",
    Retailer.OVERCLOCKERS: "?page={page}",
}


def _amazon_searches(category):
    if category is Category.CPU:
        return [f"Ryzen+7+{model}" for model in CPU_MODELS]
    if category is Category.GPU:
        return ["Radeon+RX+9070+XT"]
    if category is Category.RTX_5080:
        return ["GeForce+RTX+5080"]
    if category is Category.RTX_5070_TI:
        return ["GeForce+RTX+5070+Ti"]
    # The general RAM search, then one per capacity.
    return ["DDR5+RAM"] + [f"{size}GB+DDR5+RAM" for size in RAM_CAPACITIES]


def _amazon_page(category, page):
    """The search, and the results page within it, that page number `page` stands for."""
    # CPU searches name the exact model, so their later pages are other products.
    per_search = 1 if category is Category.CPU else AMAZON_RESULT_PAGES
    search, result_page = divmod(page - 1, per_search)
    return search, result_page + 1


def page_url(retailer: Retailer, category: Category, page):
    if retailer.is_amazon:
        search, result_page = _amazon_page(category, page)
        query = _amazon_searches(category)[search]
        more = "" if result_page == 1 else f"&page={result_page}"
        return f"{retailer.base}/s?k={query}&i=computers{more}"
    more = "" if page == 1 else _LATER_PAGES.get(retailer, "").format(page=page)
    return retailer.base + _CATALOGS[retailer][category].format(page=page, more=more)


def download(retailer, category, page):
    return _get(retailer, page_url(retailer, category, page))


def _get(retailer, url):
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*", "Accept-Encoding": "gzip"}
    if retailer is Retailer.AMAZON_UK:
        # Amazon UK shows euro prices to Irish visitors unless GBP is requested.
        headers["Cookie"] = "i18n-prefs=GBP"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=12) as response:
        body = response.read()
        if response.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    return body.decode("utf-8", errors="replace")


def seller(retailer, asin):
    """Who sells an Amazon listing, as (seller ID, name), or None if nobody does right now."""
    time.sleep(AMAZON_SEARCH_DELAY)
    return amazon.parse_seller(_get(retailer, f"{retailer.base}/dp/{asin}"))


def parse(body, retailer, category):
    """Returns the offers on a page and whether there are no more pages to read."""
    if retailer is Retailer.PARADIGIT:
        return paradigit.parse_page(body, category), False
    offers = retailers.parse_page(body, retailer, category)
    return offers, retailer is Retailer.ELARA and not offers


def page_count(retailer, category, pages):
    if retailer.is_amazon:
        searches = len(_amazon_searches(category))
        return searches if category is Category.CPU else searches * AMAZON_RESULT_PAGES
    return 1 if retailer is Retailer.SCAN else pages


def _fetch_amazon(retailer, category):
    """Runs every Amazon search, then reads watched products.

    A blocked or empty page skips the rest of its search.
    """
    offers = {}
    errors = []
    read = 0
    skipped = None
    for page in range(1, page_count(retailer, category, 1) + 1):
        search, _ = _amazon_page(category, page)
        if search == skipped:
            continue
        if page > 1:
            time.sleep(AMAZON_SEARCH_DELAY)
        try:
            found = amazon.parse_page(download(retailer, category, page), retailer, category)
        except (OSError, HTTPException, ValueError, EOFError) as error:
            errors.append(f"catalog page {page}: {error}")
            skipped = search
            continue
        read += 1
        if not found:
            skipped = search
        for offer in found:
            offers.setdefault(offer.id, offer)
    for watched_at, asin in WATCHED.get(category, ()):
        if watched_at is not retailer:
            continue
        time.sleep(AMAZON_SEARCH_DELAY)
        try:
            body = _get(retailer, f"{retailer.base}/dp/{asin}")
            offer = amazon.parse_product(body, retailer, category, asin)
        except (OSError, HTTPException, ValueError, EOFError) as error:
            errors.append(f"product {asin}: {error}")
            continue
        read += 1
        offers[asin] = offer  # the product page is more exact than a search result
    if not read:
        raise RuntimeError(errors[0])
    warning = None
    if errors:
        more = f" (and {len(errors) - 1} more)" if len(errors) > 1 else ""
        warning = f"Partial refresh · {errors[0]}{more}"
    return Catalog([offers[key] for key in sorted(offers)], warning)


def fetch(retailer, category, pages):
    """Reads a store's catalog. A failure after page 1 keeps what was already read."""
    if retailer.is_amazon:
        return _fetch_amazon(retailer, category)
    offers = {}
    warning = None
    for page in range(1, page_count(retailer, category, pages) + 1):
        try:
            try:
                body = download(retailer, category, page)
            except urllib.error.HTTPError as error:
                if error.code == 404 and page > 1:
                    break
                raise
            found, last_page = parse(body, retailer, category)
        except NoListings as error:
            # An empty page after the first means the catalog has ended.
            if page == 1:
                raise RuntimeError(f"catalog page 1: {error}") from error
            break
        except (OSError, HTTPException, ValueError, EOFError) as error:
            message = f"catalog page {page}: {error}"
            if page == 1:
                raise RuntimeError(message) from error
            warning = f"Partial refresh · {message}"
            break
        for offer in found:
            offers.setdefault(offer.id, offer)
        if last_page:
            break
    return Catalog([offers[key] for key in sorted(offers)], warning)
