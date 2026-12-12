"""Downloading each store's catalog."""

import gzip
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from http.client import HTTPException

from ..models import CPU_MODELS, RAM_CAPACITIES, Category, Offer, Retailer
from . import amazon, cex, paradigit, retailers
from .text import NoListings

USER_AGENT = "ram-gpu-watch/0.1"
AMAZON_SEARCH_DELAY = 2


@dataclass
class Catalog:
    offers: list[Offer]
    warning: str | None = None


# Catalog paths per store, for RAM, GPU and CPU. {more} is where later pages are
# asked for, using the store's entry in _LATER_PAGES, and {page} is the page number.
_CATALOGS = {
    Retailer.PARADIGIT: (
        "/components/ram/page/{page}",
        "/components/graphics-cards/page/{page}",
        "/components/processors/page/{page}",
    ),
    Retailer.MEMORYC: (
        "/computer-memory/ddr5/c-251{more}?fc=IE",
        "/computer-components/gpu-graphics-cards/c-158{more}?fc=IE",
        "/computer-components/processors/desktop-processors/c-163/amd/b-289{more}?fc=IE",
    ),
    Retailer.CASEKING: (
        "/en/pc-components/memory/ddr5?page={page}",
        "/en/pc-components/graphics-cards/amd/rx-9000/radeon-rx-9070-xt?page={page}",
        "/en/pc-components?q=ryzen+7+x3d&page={page}",
    ),
    Retailer.ELARA: (
        "/computer-parts/memory-and-ram/desktop-ram/ddr5{more}",
        "/computer-parts/graphics-and-media-cards/graphics-cards/f/amd-radeon-rx-9070-xt{more}",
        "/computer-parts/cpu-and-processors/processors/f/ryzen-7{more}",
    ),
    Retailer.OVERCLOCKERS: (
        "/pc-components/ram-computer-memory/ddr5-ram{more}",
        "/pc-components/graphics-cards/amd-graphics-cards/amd-radeon-rx-9070-xt-graphics-cards{more}",
        "/pc-components/processors{more}",
    ),
    Retailer.SCAN: (
        "/shop/computer-hardware/memory-ram/ddr5-single-dual-channel-ram-memory-kits",
        "/shop/computer-hardware/gpu-amd-gaming/amd-radeon-rx-9070-xt-graphics-cards",
        "/shop/computer-hardware/cpu-amd-desktop/all",
    ),
}
_LATER_PAGES = {
    Retailer.MEMORYC: "/p-{page}",
    Retailer.ELARA: "?page={page}",
    Retailer.OVERCLOCKERS: "?page={page}",
}


def _amazon_query(category, page):
    if category is Category.CPU:
        return f"Ryzen+7+{CPU_MODELS[page - 1]}"
    if category is Category.GPU:
        return "Radeon+RX+9070+XT"
    # RAM page 1 is the general search, followed by one search per capacity.
    return "DDR5+RAM" if page == 1 else f"{RAM_CAPACITIES[page - 2]}GB+DDR5+RAM"


def page_url(retailer: Retailer, category: Category, page):
    if retailer is Retailer.CEX_IE:
        return cex.SEARCH_URL
    if retailer.is_amazon:
        return f"{retailer.base}/s?k={_amazon_query(category, page)}&i=computers"
    more = "" if page == 1 else _LATER_PAGES.get(retailer, "").format(page=page)
    return retailer.base + _CATALOGS[retailer][category].format(page=page, more=more)


def download(retailer, category, page):
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*", "Accept-Encoding": "gzip"}
    data = None
    if retailer is Retailer.CEX_IE:
        headers["Content-Type"] = "application/json"
        data = cex.search_body(category, page).encode()
    elif retailer is Retailer.AMAZON_UK:
        # Amazon UK shows euro prices to Irish visitors unless GBP is requested.
        headers["Cookie"] = "i18n-prefs=GBP"
    request = urllib.request.Request(page_url(retailer, category, page), data, headers)
    with urllib.request.urlopen(request, timeout=12) as response:
        body = response.read()
        if response.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    return body.decode("utf-8", errors="replace")


def parse(body, retailer, category, page):
    """Returns the offers on a page and whether there are no more pages to read."""
    if retailer is Retailer.CEX_IE:
        return cex.parse_page(body, category, page)
    if retailer is Retailer.PARADIGIT:
        return paradigit.parse_page(body, category), False
    if retailer.is_amazon:
        return amazon.parse_page(body, retailer, category), False
    offers = retailers.parse_page(body, retailer, category)
    return offers, retailer is Retailer.ELARA and not offers


def page_count(retailer, category, pages):
    if retailer.is_amazon:
        if category is Category.RAM:
            return 1 + len(RAM_CAPACITIES)
        return len(CPU_MODELS) if category is Category.CPU else 1
    return 1 if retailer is Retailer.SCAN else pages


def fetch(retailer, category, pages):
    """Reads a store's catalog. A failure after page 1 keeps what was already read."""
    offers = {}
    warning = None
    for page in range(1, page_count(retailer, category, pages) + 1):
        if retailer.is_amazon and page > 1:
            time.sleep(AMAZON_SEARCH_DELAY)
        try:
            try:
                body = download(retailer, category, page)
            except urllib.error.HTTPError as error:
                if error.code == 404 and page > 1 and retailer is not Retailer.CEX_IE:
                    break
                raise
            found, last_page = parse(body, retailer, category, page)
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
