"""Craigslist rental source.

Craigslist blocks the old RSS endpoint, but the HTML search page is served
fine and contains a clean static results list (`cl-static-search-result`) with
title, link, price, and location. We parse that — no JS, no headless browser.
"""
from __future__ import annotations

import html
import logging
import re

from core import Listing, fetch, infer_lease_term, parse_availability, parse_bedrooms, parse_price

log = logging.getLogger("housing-finder")

# Split the page into per-listing blocks, then pull each field out of the block
# on its own. (A single mega-regex lets the optional price/location groups match
# empty and silently drops them — so parse field-by-field instead.)
_BLOCK_SPLIT_RE = re.compile(r'<li class="cl-static-search-result"', re.S)
_TITLE_RE = re.compile(r'title="([^"]*)"')
_HREF_RE = re.compile(r'href="([^"]+)"')
_PRICE_DIV_RE = re.compile(r'<div class="price">([^<]*)</div>')
_LOCATION_DIV_RE = re.compile(r'<div class="location">\s*([^<]*?)\s*</div>', re.S)
_PID_RE = re.compile(r"/(\d+)\.html")


def _build_url(base_url: str, section: str, max_price: int, min_bed: int, max_bed: int) -> str:
    return (
        f"{base_url.rstrip('/')}/{section}?format=html"
        f"&max_price={max_price}&min_bedrooms={min_bed}&max_bedrooms={max_bed}"
    )


def fetch_listings(cfg: dict) -> list[Listing]:
    base_url = str(cfg.get("base_url", "")).strip()
    if not base_url:
        log.warning("craigslist: set sources.craigslist.base_url before enabling this source")
        return []
    sections = cfg.get("sections", ["apa"])
    caps = cfg["_price_caps"]          # injected by finder: {bedrooms: cap}
    beds = cfg["_bedrooms"]            # injected by finder: [1, 2]
    housing_types = set(cfg.get("_housing_types", []))

    if housing_types:
        wants_roommates = "roommates" in housing_types
        wants_apartments = bool(housing_types - {"roommates"})
        sections = [
            section for section in sections
            if (section == "roo" and wants_roommates)
            or (section != "roo" and wants_apartments)
        ]

    # One fetch per section, sized to the most generous cap we care about.
    max_price = max(caps.get(b, 0) for b in beds) or max(caps.values())
    min_bed, max_bed = min(beds), max(beds)

    out: list[Listing] = []
    for section in sections:
        # rooms/shares ("roo") have no bedroom field; don't constrain it.
        if section == "roo":
            url = f"{base_url.rstrip('/')}/roo?format=html&max_price={max_price}"
        else:
            url = _build_url(base_url, section, max_price, min_bed, max_bed)
        page = fetch(url)
        out.extend(_parse(page, section))
    return out


def _parse(page: str, section: str) -> list[Listing]:
    results: list[Listing] = []
    # Skip element [0]: text before the first listing block.
    for block in _BLOCK_SPLIT_RE.split(page)[1:]:
        href_m = _HREF_RE.search(block)
        if not href_m:
            continue
        url = href_m.group(1)
        pid_m = _PID_RE.search(url)
        if not pid_m:
            continue
        title_m = _TITLE_RE.search(block)
        price_m = _PRICE_DIV_RE.search(block)
        loc_m = _LOCATION_DIV_RE.search(block)
        title = html.unescape(title_m.group(1) if title_m else "").strip()
        location = html.unescape(loc_m.group(1) if loc_m else "").strip()
        text = f"{title} {location} {url}"
        price = parse_price(price_m.group(1) if price_m else "")
        # rooms have no bed field; treat as a single (0/1) via title.
        beds = parse_bedrooms(title)
        if beds is None and section == "roo":
            beds = 1
        results.append(
            Listing(
                source="craigslist",
                id=pid_m.group(1),
                title=title,
                price=price,
                bedrooms=beds,
                location=location,
                url=url,
                housing_type="roommates" if section == "roo" else "apartment",
                lease_term=infer_lease_term(text),
                availability=parse_availability(text),
            )
        )
    return results
