"""Who sells each Amazon listing, remembered between scans."""

import time
from dataclasses import dataclass

from ..stores import fetch
from .files import read_json, save_json

# A seller found at a price is trusted for this long while the price stays the same.
FRESH_SECONDS = 12 * 3600
FORGET_SECONDS = 7 * 86400
# Product pages read per scan, so that Amazon isn't asked too often.
MAX_LOOKUPS = 12


@dataclass(frozen=True)
class Seller:
    id: str
    name: str


class Sellers:
    def __init__(self, path, lookups=MAX_LOOKUPS):
        self.path = path
        self.lookups = lookups
        self.errors = []
        try:
            data = read_json(path, {})
        except (OSError, ValueError):
            data = {}
        self.entries = data if isinstance(data, dict) else {}

    def _entry(self, offer):
        entry = self.entries.get(f"{offer.retailer.key}:{offer.id}")
        if isinstance(entry, dict) and entry.get("price") == offer.price and entry.get("id"):
            return entry
        return None

    def known(self, offer):
        """The seller last seen at this listing's price, however long ago."""
        entry = self._entry(offer)
        return Seller(entry["id"], entry.get("name") or entry["id"]) if entry else None

    def find(self, offer):
        """The seller, reading the product page if it isn't known or is out of date."""
        entry = self._entry(offer)
        if entry and time.time() - entry.get("at", 0) < FRESH_SECONDS:
            return self.known(offer)
        if self.lookups <= 0:
            return self.known(offer)
        self.lookups -= 1
        try:
            found = fetch.seller(offer.retailer, offer.id)
        except Exception as error:  # a failed lookup must not stop the alert
            self.errors.append(f"{offer.retailer.label} {offer.id}: {error}")
            return self.known(offer)
        if found is None:
            return None
        self.entries[f"{offer.retailer.key}:{offer.id}"] = {
            "id": found[0],
            "name": found[1],
            "price": offer.price,
            "at": int(time.time()),
        }
        return Seller(*found)

    def save(self):
        cutoff = time.time() - FORGET_SECONDS
        save_json(
            self.path,
            {
                key: entry
                for key, entry in self.entries.items()
                if isinstance(entry, dict) and entry.get("at", 0) >= cutoff
            },
        )
