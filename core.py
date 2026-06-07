"""Shared types and helpers for housing-finder. Stdlib only."""
from __future__ import annotations

import gzip
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


@dataclass
class Listing:
    """One normalized rental listing, produced by every source."""

    source: str          # "craigslist", "zillow", ...
    id: str              # stable per-source id (used for dedupe)
    title: str
    price: int | None    # monthly rent in dollars, None if unknown
    bedrooms: int | None  # 0 = studio, None if unknown
    location: str
    url: str
    housing_type: str = ""  # apartment, roommates, etc.; used for preferences
    lease_term: str = ""     # year, month_to_month, summer, short_term, unknown
    availability: str = ""   # human-readable availability date/window

    @property
    def key(self) -> str:
        return f"{self.source}:{self.id}"


def fetch(url: str, *, headers: dict | None = None, retries: int = 2,
          timeout: int = 30) -> str:
    """GET a URL with a browser-like UA and basic retry. Returns text."""
    hdrs = {
        "User-Agent": BROWSER_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip",
    }
    if headers:
        hdrs.update(headers)
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return raw.decode("utf-8", errors="replace")
        except (urllib.error.URLError, urllib.error.HTTPError, OSError) as e:
            last_err = e
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"fetch failed for {url}: {last_err}")


_PRICE_RE = re.compile(r"\$[\s]*([\d,]+)")
_BED_RE = re.compile(r"(\d+)\s*(?:bed|br|bd|bedroom)", re.I)
_STUDIO_RE = re.compile(r"studio", re.I)
_DATE_RE = re.compile(
    r"(?:available|move-?in|starts?)[:\s-]*"
    r"([A-Z][a-z]+\.?\s+\d{1,2}(?:,\s*\d{4})?|\d{1,2}/\d{1,2}(?:/\d{2,4})?|\d{4}-\d{2}-\d{2})",
    re.I,
)


def parse_price(text: str) -> int | None:
    m = _PRICE_RE.search(text or "")
    if not m:
        return None
    try:
        return int(m.group(1).replace(",", ""))
    except ValueError:
        return None


def parse_bedrooms(text: str) -> int | None:
    """Best-effort bedroom count from free text like a title."""
    if not text:
        return None
    if _STUDIO_RE.search(text):
        return 0
    m = _BED_RE.search(text)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            return None
    return None


def infer_lease_term(text: str) -> str:
    haystack = (text or "").lower()
    if re.search(r"\bmonth[\s-]*to[\s-]*month\b|\bm2m\b", haystack):
        return "month_to_month"
    if re.search(r"\bsummer\b|\bjune\s*(?:/|and|&|-)\s*july\b", haystack):
        return "summer"
    if re.search(r"\bsublet\b|\bsublease\b|\bshort[\s-]*term\b", haystack):
        return "short_term"
    if re.search(r"\b20\d{2}\s*(?:-|to|/)\s*20\d{2}\b", haystack):
        return "year"
    if re.search(r"\b(?:12|twelve)[\s-]*month\b|\bone[\s-]*year\b|\byear[\s-]*lease\b", haystack):
        return "year"
    return "unknown"


def parse_availability(text: str) -> str:
    m = _DATE_RE.search(text or "")
    if m:
        return m.group(1).strip()
    if re.search(r"call for availability", text or "", re.I):
        return "Call for availability"
    return ""
