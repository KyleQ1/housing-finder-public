#!/usr/bin/env python3
"""Collect Zillow rental listings across result pages.

This is a debug/audit script for Zillow coverage. The daily bot intentionally
uses a smaller page cap; this script can walk deeper pages to see what Zillow
currently exposes in its embedded search-result data.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import finder
from filters import is_good_deal, ranked_listings
from sources import zillow


def _listing_row(listing) -> dict:
    return {
        "source": listing.source,
        "id": listing.id,
        "title": listing.title,
        "price": listing.price,
        "bedrooms": listing.bedrooms,
        "location": listing.location,
        "housing_type": listing.housing_type,
        "lease_term": listing.lease_term,
        "availability": listing.availability,
        "url": listing.url,
    }


def _print_text(listings, *, matches_only: bool, search: dict) -> None:
    rows = ranked_listings(listings, search) if matches_only else sorted(
        listings,
        key=lambda item: (
            item.price if item.price is not None else 999_999_999,
            item.location.lower(),
            item.title.lower(),
        ),
    )
    for listing in rows:
        price = f"${listing.price:,}/mo" if listing.price is not None else "price n/a"
        beds = (
            "studio" if listing.bedrooms == 0
            else f"{listing.bedrooms}BR" if listing.bedrooms is not None
            else "?BR"
        )
        match = "MATCH" if is_good_deal(listing, search) else "DROP"
        print(f"{match} | {price} | {beds} | {listing.title} | {listing.location}")
        print(f"  {listing.url}")


def _write_json(path: Path, listings) -> None:
    path.write_text(
        json.dumps([_listing_row(listing) for listing in listings], indent=2),
        encoding="utf-8",
    )


def _write_csv(path: Path, listings) -> None:
    rows = [_listing_row(listing) for listing in listings]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else list(_listing_row_placeholder()))
        writer.writeheader()
        writer.writerows(rows)


def _listing_row_placeholder() -> dict:
    return {
        "source": "",
        "id": "",
        "title": "",
        "price": "",
        "bedrooms": "",
        "location": "",
        "housing_type": "",
        "lease_term": "",
        "availability": "",
        "url": "",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--max-pages",
        type=int,
        default=25,
        help="maximum Zillow result pages to try per region",
    )
    ap.add_argument(
        "--region-url",
        action="append",
        dest="region_urls",
        help="override Zillow search URL; can be repeated",
    )
    ap.add_argument(
        "--matches-only",
        action="store_true",
        help="print only listings that pass the current housing filters",
    )
    ap.add_argument("--json-out", type=Path, help="write all collected listings to JSON")
    ap.add_argument("--csv-out", type=Path, help="write all collected listings to CSV")
    ap.add_argument("--verbose", "-v", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    cfg = finder.load_config()
    search = cfg["search"]
    search["region"] = search.get("region", {})
    source_cfg = dict(cfg.get("sources", {}).get("zillow", {}))
    source_cfg["enabled"] = True
    source_cfg["max_pages"] = max(1, args.max_pages)
    if args.region_urls:
        source_cfg["region_urls"] = args.region_urls

    listings = zillow.fetch_listings(source_cfg)
    matches = [listing for listing in listings if is_good_deal(listing, search)]
    print(
        f"Collected {len(listings)} Zillow listing(s); "
        f"{len(matches)} match current filters."
    )
    if args.json_out:
        _write_json(args.json_out, listings)
        print(f"Wrote JSON: {args.json_out}")
    if args.csv_out:
        _write_csv(args.csv_out, listings)
        print(f"Wrote CSV: {args.csv_out}")
    _print_text(matches if args.matches_only else listings, matches_only=args.matches_only, search=search)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
