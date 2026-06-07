"""Example source module.

Copy this file to `sources/<your_source>.py`, update the parser, then add:

[sources.your_source]
enabled = true
module = "sources.your_source"
url = "https://example.com/rentals"
default_location = "Example City"
"""
from __future__ import annotations

import html
import re
from urllib.parse import urljoin

from core import Listing, fetch, infer_lease_term, parse_availability, parse_bedrooms, parse_price

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_CARD_RE = re.compile(r"<article\b(?P<body>.*?)</article>", re.I | re.S)
_LINK_RE = re.compile(r"href=['\"](?P<href>[^'\"]+)['\"]", re.I)


def _text(value: str) -> str:
    return _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", value or ""))).strip()


def fetch_listings(cfg: dict) -> list[Listing]:
    url = str(cfg.get("url", "")).strip()
    if not url:
        return []
    page = fetch(url)
    out: list[Listing] = []
    for index, match in enumerate(_CARD_RE.finditer(page), start=1):
        body = match.group("body")
        title = _text(body)
        if not title:
            continue
        link_m = _LINK_RE.search(body)
        listing_url = urljoin(url, html.unescape(link_m.group("href"))) if link_m else url
        out.append(
            Listing(
                source=str(cfg.get("_source_name", "example_source")),
                id=f"{index}:{listing_url}",
                title=title[:120],
                price=parse_price(title),
                bedrooms=parse_bedrooms(title),
                location=str(cfg.get("default_location", "")),
                url=listing_url,
                housing_type=str(cfg.get("housing_type", "apartment")),
                lease_term=infer_lease_term(title),
                availability=parse_availability(title),
            )
        )
    return out
