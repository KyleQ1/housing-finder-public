"""Generate room-offer post drafts from a listing URL.

This does not auto-post anywhere. It extracts what it can, suggests roommate
pricing scenarios, downloads a small photo set for review, and writes platform
specific drafts with placeholders for details only the user can know.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import time
import urllib.request
from pathlib import Path
from urllib.parse import urljoin, urlparse

from core import BROWSER_UA, fetch, parse_bedrooms, parse_price

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_META_RE = re.compile(
    r"<meta\s+[^>]*(?:property|name)=[\"'](?P<name>[^\"']+)[\"'][^>]*"
    r"content=[\"'](?P<content>[^\"']*)[\"'][^>]*>",
    re.I | re.S,
)
_IMG_RE = re.compile(
    r"<img\s+[^>]*(?:src|data-src|data-lazy-src)=[\"'](?P<src>[^\"']+)[\"'][^>]*>",
    re.I | re.S,
)
_JSON_IMAGE_RE = re.compile(r'"url"\s*:\s*"(?P<url>https?://[^"]+)"')
_PRICE_SPAN_RE = re.compile(r'<span\s+class="price">\s*(?P<price>\$[\d,]+)', re.I)
_LD_POSTING_RE = re.compile(
    r'<script[^>]+id="ld_posting_data"[^>]*>(?P<json>.*?)</script>',
    re.I | re.S,
)


def _text(value: str) -> str:
    return _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", value or ""))).strip()


def _meta(page: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in _META_RE.finditer(page):
        out[m.group("name").lower()] = html.unescape(m.group("content")).strip()
    return out


def _title(page: str, meta: dict[str, str]) -> str:
    posting = _ld_posting(page)
    if posting.get("name"):
        return _text(str(posting["name"]))
    for key in ("og:title", "twitter:title"):
        if meta.get(key):
            return _text(meta[key])
    m = _TITLE_RE.search(page)
    return _text(m.group(1)) if m else "Room near campus"


def _description(page: str, meta: dict[str, str]) -> str:
    for key in ("og:description", "twitter:description", "description"):
        if meta.get(key):
            return _text(meta[key])
    return _text(page)[:800]


def _ld_posting(page: str) -> dict:
    m = _LD_POSTING_RE.search(page)
    if not m:
        return {}
    try:
        return json.loads(html.unescape(m.group("json")))
    except json.JSONDecodeError:
        return {}


def _image_urls(page: str, meta: dict[str, str], base_url: str) -> list[str]:
    urls: list[str] = []
    for key in ("og:image", "twitter:image"):
        if meta.get(key):
            urls.append(urljoin(base_url, meta[key]))
    for m in _IMG_RE.finditer(page):
        urls.append(urljoin(base_url, html.unescape(m.group("src"))))
    for m in _JSON_IMAGE_RE.finditer(page):
        urls.append(html.unescape(m.group("url")))

    seen: set[str] = set()
    out: list[str] = []
    for url in urls:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            continue
        lowered = parsed.path.lower()
        if any(skip in lowered for skip in ("logo", "favicon", "sprite", "icon", "no_image")):
            continue
        if url in seen:
            continue
        seen.add(url)
        out.append(url)
    return out[:12]


def _slug(title: str, url: str) -> str:
    host = urlparse(url).netloc.replace("www.", "").split(":")[0]
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48]
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]
    return f"{base or host}-{digest}"


def _round_25(value: float) -> int:
    return int(round(value / 25.0) * 25)


def _pricing(total_rent: int | None, bedrooms: int | None, cfg: dict) -> dict:
    if not total_rent:
        return {
            "needs_total_rent": True,
            "note": "Add total lease rent to generate concrete roommate pricing.",
        }

    bedrooms = bedrooms or int(cfg.get("default_bedrooms", 2))
    private_fair = _round_25(total_rent / max(bedrooms, 1))
    premium_low = _round_25(total_rent * float(cfg.get("private_room_premium_low", 0.53)))
    premium_high = _round_25(total_rent * float(cfg.get("private_room_premium_high", 0.57)))
    shared_people = int(cfg.get("shared_room_people", 2))
    people_total = max(bedrooms - 1 + shared_people, 1)
    shared_low = _round_25(total_rent / people_total)
    shared_high = _round_25(total_rent * float(cfg.get("shared_room_each_high", 0.36)))

    return {
        "total_rent": total_rent,
        "bedrooms": bedrooms,
        "private_room_fair_split": private_fair,
        "private_room_suggested_range": [premium_low, premium_high],
        "shared_room_people": shared_people,
        "shared_room_each_suggested_range": [shared_low, shared_high],
        "caution": (
            "Confirm the lease, landlord rules, occupancy limits, and local rules "
            "before offering a shared-room setup or charging more than an even split."
        ),
    }


def _download_images(urls: list[str], dest: Path) -> list[dict]:
    dest.mkdir(parents=True, exist_ok=True)
    saved: list[dict] = []
    for i, url in enumerate(urls, start=1):
        suffix = Path(urlparse(url).path).suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
            suffix = ".jpg"
        path = dest / f"photo-{i:02d}{suffix}"
        req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = resp.read(8_000_000)
            path.write_bytes(data)
            saved.append({"source_url": url, "file": str(path.name)})
        except Exception as e:
            saved.append({"source_url": url, "error": str(e)})
    return saved


def _listing_copy(data: dict, platform: str) -> str:
    pricing = data["pricing"]
    private_range = pricing.get("private_room_suggested_range")
    shared_range = pricing.get("shared_room_each_suggested_range")
    private_price = (
        f"${private_range[0]:,}-${private_range[1]:,}/mo"
        if private_range else "[ROOM RENT]/mo"
    )
    shared_price = (
        f"${shared_range[0]:,}-${shared_range[1]:,}/person/mo"
        if shared_range else "[SHARED ROOM PRICE]/person/mo"
    )
    title = data["title"]
    area = data.get("area") or "[AREA]"
    total = data.get("total_rent")
    beds = data.get("bedrooms")

    if platform == "discord":
        return (
            f"Roommate search: {area}\n"
            f"Found a {beds or '[?]'}BR place and looking for roommate fit.\n"
            f"Private room target: {private_price}. Shared-room option: {shared_price}.\n"
            "Move-in: [MOVE-IN]. Lease: [LEASE TERM]. DM me if interested.\n"
            f"Original listing: {data['url']}\n"
        )

    headline = "Room available"
    if area and area != "[AREA]":
        headline = f"Room available in {area}"
    body = [
        headline,
        "",
        f"I found a promising {beds or '[?]'}BR place and am looking for the right roommate setup.",
        f"Original listing: {title}",
        f"Listing link: {data['url']}",
        "",
        "Room setup options:",
        f"- Private room: {private_price}",
        f"- Possible shared-room setup for 2 people: {shared_price}",
        "",
        "Known details:",
        f"- Total rent for the place: ${total:,}/mo" if total else "- Total rent for the place: [TOTAL RENT]",
        f"- Area: {area}",
        "- Move-in: [MOVE-IN DATE]",
        "- Lease term: [LEASE TERM]",
        "- Bathroom: [PRIVATE/SHARED BATH]",
        "- Utilities: [INCLUDED/ESTIMATE]",
        "- Deposit: [DEPOSIT]",
        "- Parking: [PARKING]",
        "- Pets: [PETS]",
        "- Furnished: [FURNISHED?]",
        "",
        "About the roommate fit:",
        "- Student, grad student, or working professional preferred",
        "- Clean, communicative, respectful with shared spaces",
        "- Tell me your budget, move-in timing, and a little about yourself",
        "",
        "Photos are from the source listing; I will confirm details before anything is final.",
    ]
    if platform == "craigslist":
        body.insert(1, "Private room / shared housing")
    if platform == "campus_portal":
        body.append("\nCampus portal notes: verify the post follows platform rules before submitting.")
    return "\n".join(body) + "\n"


def make_room_post(url: str, cfg: dict, out_root: Path) -> Path:
    page = fetch(url)
    meta = _meta(page)
    posting = _ld_posting(page)
    title = _title(page, meta)
    description = _description(page, meta)
    text_blob = f"{title} {description} {_text(page)[:12000]}"
    price_m = _PRICE_SPAN_RE.search(page)
    total_rent = parse_price(price_m.group("price") if price_m else "") or parse_price(text_blob)
    bedrooms = (
        int(posting["numberOfBedrooms"])
        if str(posting.get("numberOfBedrooms", "")).isdigit()
        else parse_bedrooms(text_blob)
    )
    area = ""
    for token in cfg.get("area_keywords", []):
        if token.lower() in text_blob.lower():
            area = token
            break

    post_dir = out_root / _slug(title, url)
    photos_dir = post_dir / "photos"
    post_dir.mkdir(parents=True, exist_ok=True)

    images = _image_urls(page, meta, url)
    saved_images = _download_images(images, photos_dir)
    data = {
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "url": url,
        "title": title,
        "description": description,
        "area": area,
        "total_rent": total_rent,
        "bedrooms": bedrooms,
        "pricing": _pricing(total_rent, bedrooms, cfg),
        "images": saved_images,
        "needs_user_input": [
            "which room is available",
            "move-in date",
            "lease term",
            "bathroom arrangement",
            "utilities/deposit/parking/pets/furnished",
            "contact method",
            "roommate preferences",
        ],
    }

    (post_dir / "listing.json").write_text(json.dumps(data, indent=2) + "\n")
    for platform in ("facebook", "craigslist", "campus_portal", "discord"):
        (post_dir / f"{platform}.md").write_text(_listing_copy(data, platform))
    (post_dir / "codex_prompt.md").write_text(
        "Refine these roommate listing drafts using the extracted listing data in "
        "`listing.json`. Keep the post accurate, do not invent amenities, and keep "
        "pricing within the suggested ranges unless the user specifies otherwise.\n"
    )
    return post_dir
