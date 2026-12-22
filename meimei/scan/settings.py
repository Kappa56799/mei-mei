"""Which stores and parts are scanned, as chosen with /scan-settings."""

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


def blocked_sellers(path):
    """Amazon sellers blocked in Discord, as {seller ID: name}."""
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
