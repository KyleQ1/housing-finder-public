"""Decide whether a listing is a 'good deal' worth alerting on."""
from __future__ import annotations

import re

from core import Listing, infer_lease_term

_BEDROOM_TYPE_RE = re.compile(r"^(\d+)\s*(?:br|bd|bed|bedroom)s?$")
DEFAULT_MAX_BEDROOMS = 8
DEFAULT_ROOM_OCCUPANCY = ["single"]


def bedroom_count_for_type(housing_type: str) -> int | None:
    item = housing_type.strip().lower()
    if item == "studio":
        return 0
    m = _BEDROOM_TYPE_RE.match(item)
    if m:
        return int(m.group(1))
    return None


def normalized_housing_types(search_cfg: dict) -> list[str]:
    groups = normalized_housing_groups(search_cfg)
    if groups:
        max_bedrooms = int(search_cfg.get("max_bedrooms", DEFAULT_MAX_BEDROOMS))
        out: list[str] = []
        for group in groups:
            if group == "studio_1br":
                out.extend(["studio", "1br"])
            elif group == "studio":
                out.append("studio")
            elif group == "1br":
                out.append("1br")
            elif group == "2br":
                out.append("2br")
            elif group in {"3br", "4br", "5br"}:
                out.append(group)
            elif group == "6br_plus":
                out.extend(f"{beds}br" for beds in range(6, max_bedrooms + 1))
            elif group == "3br_plus":
                out.extend(f"{beds}br" for beds in range(3, max_bedrooms + 1))
            elif group == "roommates":
                out.append("roommates")
        return out
    return [
        str(item).strip().lower()
        for item in search_cfg.get("housing_types", [])
        if str(item).strip()
    ]


def normalized_housing_groups(search_cfg: dict) -> list[str]:
    return [
        str(item).strip().lower()
        for item in search_cfg.get("housing_groups", [])
        if str(item).strip()
    ]


def wanted_bedrooms(search_cfg: dict) -> list[int]:
    groups = normalized_housing_groups(search_cfg)
    if groups:
        max_bedrooms = int(search_cfg.get("max_bedrooms", DEFAULT_MAX_BEDROOMS))
        beds: set[int] = set()
        for group in groups:
            if group == "studio_1br":
                beds.update({0, 1})
            elif group == "studio":
                beds.add(0)
            elif group == "1br":
                beds.add(1)
            elif group == "2br":
                beds.add(2)
            elif group in {"3br", "4br", "5br"}:
                beds.add(int(group[:1]))
            elif group == "6br_plus":
                beds.update(range(6, max_bedrooms + 1))
            elif group == "3br_plus":
                beds.update(range(3, max_bedrooms + 1))
            elif group == "roommates":
                beds.add(1)
        return sorted(beds) or search_cfg["bedrooms"]

    housing_types = normalized_housing_types(search_cfg)
    if not housing_types:
        return search_cfg["bedrooms"]

    beds = {
        bedrooms
        for item in housing_types
        if (bedrooms := bedroom_count_for_type(item)) is not None
    }
    if "roommates" in housing_types:
        beds.add(1)
    return sorted(beds) or search_cfg["bedrooms"]


def listing_housing_type(listing: Listing) -> str:
    if listing.housing_type:
        if listing.housing_type == "roommates":
            return "roommates"
    if listing.bedrooms == 0:
        return "studio"
    if listing.bedrooms is not None and listing.bedrooms >= 1:
        return f"{listing.bedrooms}br"
    return "unknown"


def listing_housing_group(listing: Listing) -> str:
    if listing_housing_type(listing) == "roommates":
        return "roommates"
    if listing.bedrooms == 0:
        return "studio"
    if listing.bedrooms == 1:
        return "1br"
    if listing.bedrooms == 2:
        return "2br"
    if listing.bedrooms in (3, 4, 5):
        return f"{listing.bedrooms}br"
    if listing.bedrooms is not None and listing.bedrooms >= 6:
        return "6br_plus"
    if listing.bedrooms is not None and listing.bedrooms >= 3:
        return "3br_plus"
    return "unknown"


def listing_budget_bedrooms(listing: Listing) -> int | None:
    # Roommate/student listings are usually per-person rent inside a larger
    # apartment. Compare them against the single-bedroom budget, not the whole
    # apartment's bedroom count.
    if listing_housing_type(listing) == "roommates":
        return 1
    return listing.bedrooms


def room_occupancy_for(listing: Listing) -> str:
    text = _haystack(listing)
    if re.search(r"\bquad(?:ruple)?\b|\b4[\s-]*(?:person|people)\b", text):
        return "quad"
    if re.search(r"\btriple\b|\b3[\s-]*(?:person|people)\b", text):
        return "triple"
    if re.search(r"\bdouble\b|\b2[\s-]*(?:person|people)\b", text):
        return "double"
    if re.search(r"\bprivate\b|\bsingle\b|\bown room\b|\bsolo\b", text):
        return "single"
    if "shared room" in text or "student room" in text:
        return "shared"
    return "single"


def matches_room_occupancy(listing: Listing, search_cfg: dict) -> bool:
    if listing_housing_type(listing) != "roommates":
        return True
    wanted = [
        str(item).strip().lower()
        for item in search_cfg.get("roommates", {}).get("occupancy", DEFAULT_ROOM_OCCUPANCY)
        if str(item).strip()
    ]
    return not wanted or room_occupancy_for(listing) in set(wanted)


def matches_housing_preference(listing: Listing, search_cfg: dict) -> bool:
    groups = normalized_housing_groups(search_cfg)
    if groups:
        return listing_housing_type(listing) in normalized_housing_types(search_cfg)

    housing_types = normalized_housing_types(search_cfg)
    return not housing_types or listing_housing_type(listing) in housing_types


def _haystack(listing: Listing) -> str:
    return (
        f"{listing.title} {listing.location} {listing.url} "
        f"{listing.lease_term} {listing.availability}"
    ).lower().replace("-", " ")


def lease_term_for(listing: Listing) -> str:
    if listing.lease_term:
        return listing.lease_term
    return infer_lease_term(_haystack(listing))


def is_excluded(listing: Listing, search_cfg: dict) -> bool:
    exclusions = search_cfg.get("exclusions", {})
    url = (listing.url or "").lower()
    return any(
        str(fragment).strip().lower() in url
        for fragment in exclusions.get("url_contains", [])
        if str(fragment).strip()
    )


def price_cap_for_bedrooms(search_cfg: dict, bedrooms: int | None) -> int | None:
    if bedrooms is None:
        return None
    caps = search_cfg["price_caps"]
    cap = caps.get(str(bedrooms))
    if cap is not None:
        return int(cap)
    per_bedroom = search_cfg.get("default_per_bedroom_cap")
    if per_bedroom is not None and bedrooms > 0:
        return int(per_bedroom) * bedrooms
    return None


def stretch_cap_for_bedrooms(search_cfg: dict, bedrooms: int | None) -> int | None:
    target = price_cap_for_bedrooms(search_cfg, bedrooms)
    if target is None:
        return None
    stretch_caps = search_cfg.get("stretch_price_caps", {})
    if bedrooms is not None and str(bedrooms) in stretch_caps:
        return int(stretch_caps[str(bedrooms)])
    stretch_per_bedroom = search_cfg.get("stretch_per_bedroom_cap")
    if stretch_per_bedroom is not None and bedrooms is not None and bedrooms > 0:
        return int(stretch_per_bedroom) * bedrooms
    multiplier = float(search_cfg.get("stretch_multiplier", 1.0))
    return int(target * multiplier)


def is_stretch_deal(listing: Listing, search_cfg: dict) -> bool:
    target = price_cap_for_bedrooms(search_cfg, listing_budget_bedrooms(listing))
    return (
        target is not None
        and listing.price is not None
        and listing.price > target
    )


def is_good_deal(listing: Listing, search_cfg: dict) -> bool:
    wanted_beds = wanted_bedrooms(search_cfg)
    region_kw = [k.lower() for k in search_cfg.get("region", {}).get("keywords", [])]
    lease_cfg = search_cfg.get("lease", {})
    accepted_terms = [
        str(term).strip().lower()
        for term in lease_cfg.get("accepted_terms", [])
        if str(term).strip()
    ]

    if is_excluded(listing, search_cfg):
        return False
    if not matches_housing_preference(listing, search_cfg):
        return False
    if not matches_room_occupancy(listing, search_cfg):
        return False

    term = lease_term_for(listing)
    if accepted_terms and term not in accepted_terms:
        if not (term == "unknown" and lease_cfg.get("include_unknown", True)):
            return False

    beds = listing.bedrooms
    if listing_housing_type(listing) != "roommates":
        # Whole-unit bedroom count must be known and one we asked for. For
        # roommates, the selected group already matched and the unit bedroom
        # count is only context.
        if beds is None or beds not in wanted_beds:
            return False

    # Price must be known and at/under the stretch cap. The ranker heavily
    # prefers target-budget listings, but this lets excellent over-budget
    # options stay visible.
    cap = stretch_cap_for_bedrooms(search_cfg, listing_budget_bedrooms(listing))
    if cap is None or listing.price is None or listing.price > cap:
        return False

    # Region filter: keep if no keywords configured, or either the location
    # text or the listing URL slug matches a keyword.
    if region_kw:
        haystack = _haystack(listing)
        if not any(kw in haystack for kw in region_kw):
            return False

    return True


def score_listing(listing: Listing, search_cfg: dict) -> float:
    """Higher is better. Used for digest ordering, not filtering."""
    score = 0.0
    budget_beds = listing_budget_bedrooms(listing)
    cap = price_cap_for_bedrooms(search_cfg, budget_beds)
    if cap and listing.price is not None:
        if listing.price <= cap:
            score += 18.0
            score += max(0.0, min(24.0, ((cap - listing.price) / cap) * 24.0))
        else:
            stretch_cap = stretch_cap_for_bedrooms(search_cfg, budget_beds)
            overage = (listing.price - cap) / cap
            score -= min(20.0, overage * 60.0)
            if stretch_cap and listing.price <= stretch_cap:
                score += 4.0

        # Whole-unit listings that are implausibly cheap for the bedroom count
        # are often per-person student housing or teaser pricing. Keep them in
        # the pool, but make them prove themselves via location/other signals.
        if (
            listing_housing_type(listing) != "roommates"
            and listing.bedrooms is not None
            and listing.bedrooms >= 2
            and listing.price < cap * 0.45
        ):
            score -= 24.0

    housing_groups = normalized_housing_groups(search_cfg)
    if housing_groups:
        try:
            idx = housing_groups.index(listing_housing_group(listing))
            score += max(0, 6 - idx)
        except ValueError:
            pass
    else:
        housing_types = normalized_housing_types(search_cfg)
        if housing_types:
            try:
                # Earlier choices in housing_types are treated as slightly preferred.
                idx = housing_types.index(listing_housing_type(listing))
                score += max(0, 6 - idx)
            except ValueError:
                pass

    proximity_cfg = search_cfg.get("proximity", {})
    weights = proximity_cfg.get("keyword_weights", {})
    if weights:
        text = _haystack(listing)
        score += max(
            (float(weight) for keyword, weight in weights.items()
             if keyword.lower() in text),
            default=0.0,
        )

    if listing_housing_type(listing) == "roommates":
        roommate_cfg = search_cfg.get("roommates", {})
        weights = roommate_cfg.get("keyword_weights", {})
        if weights:
            text = _haystack(listing)
            score += max(
                (float(weight) for keyword, weight in weights.items()
                 if keyword.lower() in text),
                default=0.0,
            )

    return score


def ranked_listings(listings: list[Listing], search_cfg: dict) -> list[Listing]:
    return sorted(
        listings,
        key=lambda listing: (
            -score_listing(listing, search_cfg),
            listing.price if listing.price is not None else 999_999_999,
            listing.title.lower(),
        ),
    )
