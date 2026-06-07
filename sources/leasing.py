"""Configurable leasing-page source.

This source is intentionally generic for the public repo. Add leasing pages in
`config.local.toml` under `sources.leasing.pages`; each page is fetched and
lightly parsed for linked cards that contain a rent price.
"""
from __future__ import annotations

import html
import logging
import re
from urllib.parse import urljoin

from core import Listing, fetch, infer_lease_term, parse_availability, parse_bedrooms, parse_price

log = logging.getLogger("housing-finder")

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_LINK_BLOCK_RE = re.compile(
    r"<a\b(?P<attrs>[^>]*)>(?P<body>.*?)</a>",
    re.I | re.S,
)
_HREF_RE = re.compile(r"href=['\"](?P<href>[^'\"]+)['\"]", re.I)


def _text(value: str) -> str:
    return _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", value or ""))).strip()


def _listing_id(source_id: str, url: str, title: str) -> str:
    raw = re.sub(r"[^a-z0-9]+", "-", f"{url} {title}".lower()).strip("-")
    return f"{source_id}:{raw[:160] or abs(hash(url))}"


def _parse_page(page_cfg: dict) -> list[Listing]:
    source_id = str(page_cfg.get("id", "leasing")).strip() or "leasing"
    url = str(page_cfg.get("url", "")).strip()
    if not url:
        return []
    default_location = str(page_cfg.get("default_location", "")).strip()
    housing_type = str(page_cfg.get("housing_type", "apartment")).strip() or "apartment"
    html_page = fetch(url)
    out: list[Listing] = []
    for match in _LINK_BLOCK_RE.finditer(html_page):
        body = match.group("body")
        title = _text(body)
        if not title or "$" not in title:
            continue
        href_m = _HREF_RE.search(match.group("attrs"))
        listing_url = urljoin(url, html.unescape(href_m.group("href"))) if href_m else url
        out.append(
            Listing(
                source="leasing",
                id=_listing_id(source_id, listing_url, title),
                title=title[:120],
                price=parse_price(title),
                bedrooms=parse_bedrooms(title),
                location=default_location,
                url=listing_url,
                housing_type=housing_type,
                lease_term=infer_lease_term(title),
                availability=parse_availability(title),
            )
        )
    return out


def fetch_listings(cfg: dict) -> list[Listing]:
    pages = cfg.get("pages") or []
    if not pages:
        log.warning("leasing: set sources.leasing.pages before enabling this source")
        return []
    out: list[Listing] = []
    for page_cfg in pages:
        try:
            found = _parse_page(page_cfg)
            log.info("leasing:%s: %d listings", page_cfg.get("id", "page"), len(found))
            out.extend(found)
        except Exception as exc:
            log.warning("leasing:%s failed: %s", page_cfg.get("id", "page"), exc)
    return out
