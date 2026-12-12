"""Checks that each store's pages can still be read.

Run it with `uv run python scripts/check_stores.py`. It downloads the first page of
every store except Amazon, which blocks automated requests, and exits with an error if
any page can't be read, which usually means the store changed its layout.
"""

import sys

from meimei.models import Category, Retailer
from meimei.stores.fetch import fetch


def main():
    broken = []
    for retailer in Retailer:
        if retailer.is_amazon:
            continue
        for category in Category:
            try:
                catalog = fetch(retailer, category, 1)
            except Exception as error:
                broken.append(f"{retailer.label} {category.label}: {error}")
                print(f"FAIL {retailer.label} {category.label}: {error}")
            else:
                print(f"ok   {retailer.label} {category.label}: {len(catalog.offers)} listings")
    if broken:
        sys.exit(f"{len(broken)} store pages could not be read")


if __name__ == "__main__":
    main()
