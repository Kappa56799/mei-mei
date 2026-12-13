"""CeX Ireland's search API."""

import json
import math
import re

from ..models import Availability, Category, Offer, Retailer

SEARCH_URL = "https://search.webuy.io/1/indexes/*/queries"
_DESKTOP_DDR5_ID = 1086
_DESKTOP_DDR5_NAME = "Memory - Desktop DDR5"
_AMD_CPU_ID = 910
# Only the fields the parser reads, which keeps a full category to a few KB.
_FIELDS = "boxId,boxName,categoryId,categoryName,sellPrice,ecomQuantity,origin"
_PRODUCT_ID = re.compile(r"[A-Za-z0-9_-]+")


def search_body(category: Category, page):
    # categoryId is stored as text, so it needs the facet form ":" rather than "=".
    if category is Category.RAM:
        query = f"query=&filters=categoryId:{_DESKTOP_DDR5_ID}"
    elif category is Category.CPU:
        query = f"query=AM5&filters=categoryId:{_AMD_CPU_ID}"
    else:
        query = "query=9070xt"
    fields = json.dumps(_FIELDS.split(","), separators=(",", ":"))
    params = (
        f"{query}&hitsPerPage=1000&page={page - 1}"
        f"&attributesToRetrieve={fields}&attributesToHighlight=[]"
    )
    return json.dumps({"requests": [{"indexName": "prod_cex_ie", "params": params}]})


def parse_page(body, category: Category, page):
    """Returns the offers on a page and whether it was the last one."""
    try:
        (result,) = json.loads(body)["results"]
        if result["page"] != page - 1:
            raise ValueError("CeX returned the wrong search page")
        offers = [offer for hit in result["hits"] if (offer := _offer(hit, category))]
        return offers, page >= result["nbPages"]
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"reading CeX search JSON: {error!r}") from error


def _offer(hit, category):
    title, product, category_name = hit["boxName"], hit["boxId"], hit["categoryName"]
    if category is Category.RAM:
        desktop = str(hit.get("categoryId")) == str(_DESKTOP_DDR5_ID)
        if not desktop and category_name.lower() != _DESKTOP_DDR5_NAME.lower():
            return None
        specs = _DESKTOP_DDR5_NAME
    elif category is Category.CPU:
        specs = category_name
    else:
        if "graphics card" not in category_name.lower().replace("-", " "):
            return None
        specs = category_name
    origin = hit.get("origin")
    if origin is not None and origin.upper() != "IE":
        return None
    if not category.matches(title, specs) or not _PRODUCT_ID.fullmatch(product):
        return None
    if hit.get("sellPrice") is None:
        return None
    price = math.floor(hit["sellPrice"] * 100 + 0.5)
    if not 1 <= price <= 100_000_000:
        return None
    quantity = hit.get("ecomQuantity")
    if quantity is None:
        stock = Availability.UNKNOWN
    else:
        stock = Availability.IN_STOCK if quantity > 0 else Availability.UNAVAILABLE
    return Offer(
        id=product,
        title=title,
        url=f"{Retailer.CEX_IE.base}/product-detail?id={product}",
        price=price,
        stock=stock,
        retailer=Retailer.CEX_IE,
        shipping=495 if price < 10_000 else 0,
        ram_gb=category.ram_capacity(title),
        cpu_model=category.cpu_model(title),
    )
