"""Downloading each store's catalog."""

import gzip
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from http.client import HTTPException

from ..models import CPU_MODELS, RAM_CAPACITIES, Category, Offer, Retailer
from . import amazon, cex, paradigit, retailers

USER_AGENT = "ram-gpu-watch/0.1"
AMAZON_SEARCH_DELAY = 2


@dataclass
class Catalog:
    offers: list[Offer]
    warning: str | None = None


def page_url(retailer: Retailer, category: Category, page):
    ram = category is Category.RAM
    if retailer is Retailer.CEX_IE:
        return cex.SEARCH_URL
    if retailer is Retailer.PARADIGIT:
        kind = "ram" if ram else "graphics-cards" if category is Category.GPU else "processors"
        path = f"/components/{kind}/page/{page}"
    elif retailer is Retailer.MEMORYC:
        if ram:
            path = "/computer-memory/ddr5/c-251"
        elif category is Category.GPU:
            path = "/computer-components/gpu-graphics-cards/c-158"
        else:
            path = "/computer-components/processors/desktop-processors/c-163/amd/b-289"
        path += ("" if page == 1 else f"/p-{page}") + "?fc=IE"
    elif retailer is Retailer.CASEKING:
        if category is Category.CPU:
            path = f"/en/pc-components?q=ryzen+7+x3d&page={page}"
        else:
            kind = "memory/ddr5" if ram else "graphics-cards/amd/rx-9000/radeon-rx-9070-xt"
            path = f"/en/pc-components/{kind}?page={page}"
    elif retailer is Retailer.ELARA:
        if ram:
            path = "/computer-parts/memory-and-ram/desktop-ram/ddr5"
        elif category is Category.CPU:
            path = "/computer-parts/cpu-and-processors/processors/f/ryzen-7"
        else:
            path = "/computer-parts/graphics-and-media-cards/graphics-cards/f/amd-radeon-rx-9070-xt"
        path += "" if page == 1 else f"?page={page}"
    elif retailer is Retailer.OVERCLOCKERS:
        if ram:
            path = "/pc-components/ram-computer-memory/ddr5-ram"
        elif category is Category.CPU:
            path = "/pc-components/processors"
        else:
            path = "/pc-components/graphics-cards/amd-graphics-cards/amd-radeon-rx-9070-xt-graphics-cards"
        path += "" if page == 1 else f"?page={page}"
    elif retailer is Retailer.SCAN:
        if ram:
            path = "/shop/computer-hardware/memory-ram/ddr5-single-dual-channel-ram-memory-kits"
        elif category is Category.CPU:
            path = "/shop/computer-hardware/cpu-amd-desktop/all"
        else:
            path = "/shop/computer-hardware/gpu-amd-gaming/amd-radeon-rx-9070-xt-graphics-cards"
    else:
        if category is Category.CPU:
            query = f"Ryzen+7+{CPU_MODELS[page - 1]}"
        # RAM page 1 is the general search, followed by one search per capacity.
        elif not ram:
            query = "Radeon+RX+9070+XT"
        elif page == 1:
            query = "DDR5+RAM"
        else:
            query = f"{RAM_CAPACITIES[page - 2]}GB+DDR5+RAM"
        path = f"/s?k={query}&i=computers"
    return retailer.base + path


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
