"""Search preference helpers for Slack and CLI-driven selections."""
from __future__ import annotations

import copy

LEASE_OPTIONS = {
    "all": "Show all",
    "year": "Year lease",
    "month_to_month": "Month-to-month",
}

HOUSING_GROUP_OPTIONS = {
    "roommates": "Roommates",
    "studio": "Studio",
    "1br": "1BR",
    "2br": "2BR",
    "3br": "3BR",
    "4br": "4BR",
    "5br": "5BR",
    "6br_plus": "6BR+",
}

LOCATION_OPTIONS = {
    "primary": "Primary area",
    "nearby": "Nearby area",
}

ROOM_OCCUPANCY_OPTIONS = {
    "single": "Single/private",
    "double": "Double",
    "triple": "Triple",
    "quad": "Quad",
    "shared": "Shared/unknown",
}

LOCATION_KEYWORDS = {
    "primary": [],
    "nearby": [],
}

DEFAULT_PREFS = {
    "lease": "all",
    "housing_groups": ["studio", "1br", "2br"],
    "room_occupancy": ["single"],
    "budget_per_bedroom": 2000,
    "locations": ["primary", "nearby"],
}


def location_options(cfg: dict | None = None) -> dict[str, str]:
    configured = ((cfg or {}).get("search", {}).get("picker_locations", {}))
    if not configured:
        return dict(LOCATION_OPTIONS)
    return {
        str(key).strip().lower(): str(value.get("label", key)).strip() or str(key)
        for key, value in configured.items()
        if str(key).strip()
    } or dict(LOCATION_OPTIONS)


def location_keywords(cfg: dict | None = None) -> dict[str, list[str]]:
    configured = ((cfg or {}).get("search", {}).get("picker_locations", {}))
    if not configured:
        return {key: list(value) for key, value in LOCATION_KEYWORDS.items()}
    out: dict[str, list[str]] = {}
    for key, value in configured.items():
        clean_key = str(key).strip().lower()
        if not clean_key:
            continue
        out[clean_key] = [
            str(item).strip().lower()
            for item in value.get("keywords", [])
            if str(item).strip()
        ]
    return out or {key: list(value) for key, value in LOCATION_KEYWORDS.items()}


def normalize_prefs(raw: dict | None, cfg: dict | None = None) -> dict:
    prefs = dict(DEFAULT_PREFS)
    valid_locations = location_options(cfg)
    if raw:
        prefs.update({key: value for key, value in raw.items() if value not in (None, "")})

    lease = str(prefs.get("lease", DEFAULT_PREFS["lease"])).strip().lower()
    prefs["lease"] = lease if lease in LEASE_OPTIONS else DEFAULT_PREFS["lease"]

    groups = [
        str(item).strip().lower()
        for item in prefs.get("housing_groups", [])
        if str(item).strip().lower() in HOUSING_GROUP_OPTIONS
    ]
    prefs["housing_groups"] = groups or list(DEFAULT_PREFS["housing_groups"])

    occupancy = [
        str(item).strip().lower()
        for item in prefs.get("room_occupancy", [])
        if str(item).strip().lower() in ROOM_OCCUPANCY_OPTIONS
    ]
    prefs["room_occupancy"] = occupancy or list(DEFAULT_PREFS["room_occupancy"])

    locations = [
        str(item).strip().lower()
        for item in prefs.get("locations", [])
        if str(item).strip().lower() in valid_locations
    ]
    prefs["locations"] = locations or [
        item for item in DEFAULT_PREFS["locations"] if item in valid_locations
    ] or list(valid_locations)

    try:
        budget = int(prefs.get("budget_per_bedroom", DEFAULT_PREFS["budget_per_bedroom"]))
    except (TypeError, ValueError):
        budget = DEFAULT_PREFS["budget_per_bedroom"]
    prefs["budget_per_bedroom"] = max(500, min(10000, budget))
    return prefs


def apply_preferences(cfg: dict, raw_prefs: dict | None) -> dict:
    """Return a copy of cfg with Slack/user-selected search prefs applied."""
    out = copy.deepcopy(cfg)
    prefs = normalize_prefs(raw_prefs, cfg)
    search = out.setdefault("search", {})
    search["housing_groups"] = prefs["housing_groups"]
    search["housing_types"] = []
    search["bedrooms"] = list(range(0, 9))
    search.setdefault("roommates", {})["occupancy"] = prefs["room_occupancy"]

    budget = prefs["budget_per_bedroom"]
    caps = {str(bed): budget * max(1, bed) for bed in range(0, 9)}
    caps["0"] = budget
    search["price_caps"] = caps
    search["default_per_bedroom_cap"] = budget
    search["stretch_per_bedroom_cap"] = int(budget * 1.15)

    keywords: list[str] = []
    configured_keywords = location_keywords(cfg)
    for location in prefs["locations"]:
        keywords.extend(configured_keywords.get(location, []))
    search.setdefault("region", {})["keywords"] = keywords

    lease_cfg = search.setdefault("lease", {})
    if prefs["lease"] == "year":
        lease_cfg["accepted_terms"] = ["year", "unknown"]
        lease_cfg["include_unknown"] = True
    elif prefs["lease"] == "month_to_month":
        lease_cfg["accepted_terms"] = ["month_to_month", "summer", "short_term"]
        lease_cfg["include_unknown"] = False
    else:
        lease_cfg["accepted_terms"] = []
        lease_cfg["include_unknown"] = True
    return out


def preference_summary(raw_prefs: dict | None, cfg: dict | None = None) -> str:
    prefs = normalize_prefs(raw_prefs, cfg)
    valid_locations = location_options(cfg)
    lease = LEASE_OPTIONS[prefs["lease"]]
    groups = ", ".join(HOUSING_GROUP_OPTIONS[item] for item in prefs["housing_groups"])
    occupancy = ", ".join(ROOM_OCCUPANCY_OPTIONS[item] for item in prefs["room_occupancy"])
    locations = ", ".join(valid_locations[item] for item in prefs["locations"])
    return (
        f"Lease: {lease}\n"
        f"Housing: {groups}\n"
        f"Room occupancy: {occupancy}\n"
        f"Budget: ${prefs['budget_per_bedroom']:,}/bedroom\n"
        f"Locations: {locations}"
    )
