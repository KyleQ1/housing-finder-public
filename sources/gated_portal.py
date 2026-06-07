"""Generic authenticated listing portal source.

Configure `search_url`, `login_url`, and CSS selectors in `config.local.toml`.
The default selectors match common listing-card layouts but are intentionally
generic; most authenticated portals need one tuning pass against the real DOM.
"""
from __future__ import annotations

import logging
import re

import browser
from core import Listing, infer_lease_term, parse_availability, parse_bedrooms, parse_price

log = logging.getLogger("housing-finder")

DEFAULT_CARD_SELECTOR = "article, .listing, .listing-card, [data-listing-id]"

_CARD_JS = """
(selector) => Array.from(document.querySelectorAll(selector)).map(card => {
    const link = card.querySelector('a[href]');
    const id = card.getAttribute('data-listing-id') || '';
    return {
        id,
        url: link ? link.href : '',
        text: (card.innerText || '').replace(/\\s+/g, ' ').trim()
    };
}).filter(c => c.url && c.text)
"""


def fetch_listings(cfg: dict) -> list[Listing]:
    search_url = str(cfg.get("search_url", "")).strip()
    if not search_url:
        log.warning("gated_portal: set sources.gated_portal.search_url before enabling")
        return []

    session_name = str(cfg.get("session_name", "portal")).strip() or "portal"
    if not browser.has_session(session_name):
        log.warning("gated_portal: no saved session; run `python3 finder.py --login portal` first")
        return []

    selector = str(cfg.get("card_selector", DEFAULT_CARD_SELECTOR)).strip()
    location_default = str(cfg.get("default_location", "")).strip()
    housing_type = str(cfg.get("housing_type", "apartment")).strip() or "apartment"

    with browser.authed_page(session_name) as page:
        page.goto(search_url, timeout=45000, wait_until="domcontentloaded")
        page.wait_for_timeout(int(cfg.get("wait_ms", 5000)))
        if any(token in page.url.lower() for token in ("login", "auth", "cas")):
            log.warning("gated_portal: session appears expired; re-run login")
            return []
        try:
            page.wait_for_selector(selector, timeout=15000)
        except Exception:
            log.warning("gated_portal: no listing cards found with selector %r", selector)
            return []
        cards = page.evaluate(_CARD_JS, selector)

    out: list[Listing] = []
    for card in cards:
        url = card["url"]
        text = card["text"]
        match = re.search(r"(\d{4,})", card.get("id", "") or url)
        listing_id = match.group(1) if match else url
        out.append(
            Listing(
                source="gated_portal",
                id=listing_id,
                title=text[:80],
                price=parse_price(text),
                bedrooms=parse_bedrooms(text),
                location=location_default,
                url=url,
                housing_type=housing_type,
                lease_term=infer_lease_term(text),
                availability=parse_availability(text),
            )
        )
    log.info("gated_portal: parsed %d cards", len(out))
    return out
