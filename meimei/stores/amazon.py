"""Amazon search result pages."""

import re

from ..models import Availability, Category, Offer, Retailer
from .text import money_parts, plain_text

_CARD = re.compile(
    r"""<div\b[^>]*\bdata-component-type\s*=\s*["']s-search-result["'][^>]*>""", re.I | re.S
)
# Every item in the results list, search result or not, has a data-index.
_RESULT_ITEM = re.compile(r"""<div\b[^>]*\bdata-index\s*=""", re.I)
_ASIN = re.compile(r"""\bdata-asin\s*=\s*["']([a-z0-9]{10})["']""", re.I)
_TITLE = re.compile(r"<h2\b[^>]*>(.*?)</h2\s*>", re.I | re.S)
_PRICE_SPAN = re.compile(
    r"""<span\b[^>]*\bclass\s*=\s*["']([^"']+)["'][^>]*>\s*"""
    r"""<span\b[^>]*\bclass\s*=\s*["']a-offscreen["'][^>]*>([^<]+)</span>""",
    re.I | re.S,
)
_AMOUNTS = {
    Retailer.AMAZON_IE: re.compile(r"€\s*(\d{1,3}(?:,\d{3})+|\d+)\.(\d{2})"),
    Retailer.AMAZON_DE: re.compile(r"(\d{1,3}(?:\.\d{3})+|\d+),(\d{2})\s*€"),
    Retailer.AMAZON_ES: re.compile(r"(\d{1,3}(?:\.\d{3})+|\d+),(\d{2})\s*€"),
    Retailer.AMAZON_FR: re.compile(r"(\d{1,3}(?:[ .]\d{3})+|\d+),(\d{2})\s*€"),
    Retailer.AMAZON_UK: re.compile(r"£\s*(\d{1,3}(?:,\d{3})+|\d+)\.(\d{2})"),
}
_UNAVAILABLE = re.compile(
    r"\b(?:out of stock|(?:currently|temporarily) (?:unavailable|not available)|sold out"
    r"|nicht auf lager|(?:derzeit|momentan|zurzeit|vorübergehend) nicht (?:verfügbar|lieferbar)"
    r"|nicht mehr verfügbar|ausverkauft|no disponible por el momento"
    r"|temporalmente no disponible|agotado|actuellement indisponible"
    r"|temporairement indisponible|(?:en )?rupture de stock)\b",
    re.I,
)
_NOT_A_COMPONENT = re.compile(
    r"\b(?:motherboard|mainboard|desktop pc|gaming pc|gaming-pc|bundle|water block|waterblock"
    r"|kühlblock|wasserk\S{0,2}hler|backplate|gaming computer|gaming desktop|prebuilt"
    r"|fertig-pc|komplett-pc|mini-pc)\b",
    re.I,
)
_RAM_WORD = re.compile(
    r"\b(?:ram|sodimm|dimm|memory|arbeitsspeicher|speichermodul|speicherkit)\b", re.I
)


_GPU_FLOOR = 40_000  # cents or pence


def _price(body, retailer):
    for span in _PRICE_SPAN.finditer(body):
        classes = span[1].split()
        # a-text-price marks the crossed-out reference price.
        if "a-price" not in classes or "a-text-price" in classes:
            continue
        amount = _AMOUNTS[retailer].fullmatch(plain_text(span[2]))
        if amount and (cents := money_parts(amount[1], amount[2])):
            return cents
    return None


def parse_page(html, retailer: Retailer, category: Category):
    cards = list(_CARD.finditer(html))
    offers = []
    recognised = 0
    for index, card in enumerate(cards):
        asin = _ASIN.search(card[0])
        if not asin:
            continue
        # A card ends at the next item, so the last one doesn't run into the
        # sponsored carousels below the results and take a price from them.
        end = cards[index + 1].start() if index + 1 < len(cards) else len(html)
        item = _RESULT_ITEM.search(html, card.end(), end)
        body = html[card.end() : item.start() if item else end]
        heading = _TITLE.search(body)
        if not heading:
            continue
        title = plain_text(heading[1])
        recognised += 1
        if not category.matches(title) or _NOT_A_COMPONENT.search(title):
            continue
        if category is Category.RAM and not _RAM_WORD.search(title):
            continue
        price = _price(body, retailer)
        # No new RX 9070 XT sells for this little: it's a part for one, or a scam.
        if category is Category.GPU and price is not None and price < _GPU_FLOOR:
            continue
        unavailable = bool(_UNAVAILABLE.search(plain_text(body)))
        if price is None and not unavailable:
            continue
        product = asin[1].upper()
        offers.append(
            Offer(
                id=product,
                title=title,
                url=f"{retailer.base}/dp/{product}",
                price=price,
                stock=Availability.UNAVAILABLE if unavailable else Availability.IN_STOCK,
                retailer=retailer,
                ram_gb=category.ram_capacity(title),
                cpu_model=category.cpu_model(title),
            )
        )
    if not recognised and "s-no-results" not in html:
        raise ValueError("Amazon search results unavailable (blocked or storefront layout changed)")
    return offers
