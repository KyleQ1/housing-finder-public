"""Zillow rentals — best-effort, via CloakBrowser stealth Chromium.

Zillow runs PerimeterX bot detection, so we drive a stealth browser. We don't
scrape the lazy-loaded DOM cards; instead we read the listing data Zillow embeds
in the page's `__NEXT_DATA__` JSON, which is far more stable.

Best-effort by nature: if Zillow tightens detection, this source may start
returning nothing. It runs once a day (see interval_hours) to stay low-profile,
and never touches credentials.
"""
from __future__ import annotations

import json
import logging

import browser
from core import Listing, infer_lease_term, parse_availability, parse_bedrooms, parse_price

log = logging.getLogger("housing-finder")

REGION_URLS: list[str] = []

_NEXT_DATA_JS = "el => el.textContent"
_BLOCK_TITLES = ("access to this page has been denied", "human verification")


def _list_results(next_data: str) -> list[dict]:
    data = json.loads(next_data)
    try:
        return (data["props"]["pageProps"]["searchPageState"]
                ["cat1"]["searchResults"]["listResults"])
    except (KeyError, TypeError):
        return []


def _beds(val) -> int | None:
    """Zillow gives beds as an int, a bare '2', or 'Studio' — handle all."""
    if isinstance(val, int):
        return val
    s = str(val).strip()
    if s.isdigit():
        return int(s)
    return parse_bedrooms(s)


def _abs_url(detail_url: str) -> str:
    if detail_url.startswith("http"):
        return detail_url
    return "https://www.zillow.com" + detail_url


def _page_url(url: str, page_number: int) -> str:
    if page_number <= 1:
        return url
    base = url.rstrip("/")
    return f"{base}/{page_number}_p/"


def _to_listings(results: list[dict]) -> list[Listing]:
    out: list[Listing] = []
    for r in results:
        zpid = str(r.get("zpid", ""))
        url = _abs_url(r.get("detailUrl", ""))
        addr = r.get("address", "") or ""
        units = r.get("units")
        if units:
            # Multi-unit building: one listing per unit (zpid is a lat-long
            # here, so disambiguate by index).
            for i, u in enumerate(units):
                out.append(Listing(
                    source="zillow",
                    id=f"{zpid}:{i}",
                    title=f"{r.get('statusText') or addr} ({u.get('beds')}BR)",
                    price=parse_price(str(u.get("price", ""))),
                    bedrooms=_beds(u.get("beds")),
                    location=addr,
                    url=url,
                    housing_type="apartment",
                    lease_term=infer_lease_term(f"{addr} {u}"),
                    availability=parse_availability(f"{addr} {u}"),
                ))
        else:
            out.append(Listing(
                source="zillow",
                id=zpid or url,
                title=r.get("statusText") or addr,
                price=parse_price(str(r.get("price", ""))),
                bedrooms=_beds(r.get("beds")),
                location=addr,
                url=url,
                housing_type="apartment",
                lease_term=infer_lease_term(f"{addr} {r}"),
                availability=parse_availability(f"{addr} {r}"),
            ))
    return out


def fetch_listings(cfg: dict) -> list[Listing]:
    region_urls = cfg.get("region_urls", REGION_URLS)
    if not region_urls:
        log.warning("zillow: set sources.zillow.region_urls before enabling this source")
        return []
    max_pages = max(1, int(cfg.get("max_pages", 2)))
    out: list[Listing] = []
    with browser.authed_page("zillow", stealth=True) as page:
        for url in region_urls:
            seen_pages: set[str] = set()
            for page_number in range(1, max_pages + 1):
                page_url = _page_url(url, page_number)
                try:
                    page.goto(page_url, timeout=60000, wait_until="domcontentloaded")
                    page.wait_for_timeout(2000)
                    if page.url in seen_pages:
                        break
                    seen_pages.add(page.url)
                    if any(b in page.title().lower() for b in _BLOCK_TITLES):
                        log.warning("zillow: blocked on %s", page_url)
                        break
                    nd = page.eval_on_selector("script#__NEXT_DATA__", _NEXT_DATA_JS)
                    results = _list_results(nd)
                    log.info(
                        "zillow: %s page %d -> %d results",
                        url.split("/")[-3],
                        page_number,
                        len(results),
                    )
                    if not results:
                        break
                    out.extend(_to_listings(results))
                except Exception as e:
                    log.warning("zillow: %s failed: %s", page_url, e)
                    break
    deduped: dict[str, Listing] = {}
    for listing in out:
        deduped.setdefault(listing.key, listing)
    return list(deduped.values())
