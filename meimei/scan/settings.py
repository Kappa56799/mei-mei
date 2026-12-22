"""Which stores and parts are scanned, and which Amazon sellers are blocked."""

import re

from ..models import Category, Retailer
from .files import read_json, save_json, state_dir


def path_for(channel_id):
    return state_dir() / f"discord-{channel_id}.settings.json"


def read(path):
    """The stores and parts turned off. Names that no longer exist are ignored."""
    data = read_json(path, {})
    if not isinstance(data, dict):
        raise ValueError("expected an object of turned-off stores and parts")
    stores = {retailer for retailer in Retailer if retailer.key in data.get("off_stores", [])}
    parts = {category for category in Category if category.name in data.get("off_parts", [])}
    return stores, parts


_SELLER_ID = re.compile(r"A(?=[A-Z]*\d)[0-9A-Z]{7,19}")
_SELLER_IN_URL = re.compile(r"[?&](?:seller|me)=(A[0-9A-Z]{7,19})\b", re.I)
# Characters that could break the Discord menus or messages that show seller names.
_NOT_IN_NAMES = re.compile(r"[\\*_~`|<>\[\]()#@:]")


def seller_label(name):
    """A seller name that is safe to show in Discord and to put in a button ID."""
    return " ".join(_NOT_IN_NAMES.sub("", name).split())[:60]


def _name_key(name):
    return "name:" + " ".join(name.casefold().split())


def typed_seller(text):
    """The (key, label) to block for a seller ID, a link to a seller's page, or a seller name."""
    text = text.strip()
    if found := _SELLER_IN_URL.search(text):
        return found[1].upper(), found[1].upper()
    if _SELLER_ID.fullmatch(text):
        return text, text
    label = seller_label(text)
    if not label:
        raise ValueError("type a seller name, seller ID or link to the seller's Amazon page")
    return _name_key(label), label


def is_blocked(seller, blocked):
    """Whether a seller is blocked by its ID or, for sellers blocked by typing a name, its name."""
    return seller is not None and (
        seller.id in blocked or _name_key(seller_label(seller.name)) in blocked
    )


def blocked_sellers(path):
    """Amazon sellers blocked in Discord, as {seller ID, or name: and the name typed: label}."""
    data = read_json(path, {})
    sellers = data.get("blocked_sellers", {}) if isinstance(data, dict) else None
    if not isinstance(sellers, dict):
        raise ValueError("expected blocked_sellers to map seller IDs to names")
    return {str(key): str(name) for key, name in sellers.items()}


def _update(path, **changes):
    data = read_json(path, {})
    save_json(path, {**(data if isinstance(data, dict) else {}), **changes})


def save(path, stores, parts):
    _update(
        path,
        off_stores=[retailer.key for retailer in Retailer if retailer in stores],
        off_parts=[category.name for category in Category if category in parts],
    )


def save_blocked_sellers(path, sellers):
    _update(path, blocked_sellers=dict(sorted(sellers.items())))


def paused_labels(stores, parts):
    return [r.label for r in Retailer if r in stores] + [c.label for c in Category if c in parts]
