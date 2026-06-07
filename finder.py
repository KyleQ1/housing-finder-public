#!/usr/bin/env python3
"""housing-finder — configurable rental deal finder.

Runs every enabled source, keeps only good deals (price under the per-bedroom
cap), drops anything seen before, and posts the new ones to Slack.

Usage:
    python3 finder.py            # normal run
    python3 finder.py --dry-run  # find + print, don't record as seen, don't post
    python3 finder.py --scrape-only  # refresh inventory, don't post or mark seen
"""
from __future__ import annotations

import argparse
import copy
import importlib
import logging
import os
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import notify
from preferences import apply_preferences
import room_post
import store
from filters import (
    is_good_deal,
    normalized_housing_types,
    price_cap_for_bedrooms,
    ranked_listings,
    stretch_cap_for_bedrooms,
    wanted_bedrooms,
)

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

log = logging.getLogger("housing-finder")

BUILTIN_SOURCE_MODULES = {
    "craigslist": "sources.craigslist",
    "leasing": "sources.leasing",
    "zillow": "sources.zillow",
    "gated_portal": "sources.gated_portal",
}

DAILY_EMAIL_GROUPS = [
    (
        "Roommates: single/private rooms",
        {
            "lease": "all",
            "housing_groups": ["roommates"],
            "room_occupancy": ["single"],
            "budget_per_bedroom": 2000,
            "locations": ["primary", "nearby"],
        },
    ),
    (
        "Studio / 1BR",
        {
            "lease": "all",
            "housing_groups": ["studio", "1br"],
            "budget_per_bedroom": 2000,
            "locations": ["primary", "nearby"],
        },
    ),
    (
        "2BR",
        {
            "lease": "all",
            "housing_groups": ["2br"],
            "budget_per_bedroom": 2000,
            "locations": ["primary", "nearby"],
        },
    ),
    (
        "3BR good-price watch",
        {
            "lease": "all",
            "housing_groups": ["3br"],
            "budget_per_bedroom": 1800,
            "locations": ["primary", "nearby"],
        },
    ),
]

SHARED_INVENTORY_PREFS = {
    "lease": "all",
    "housing_groups": ["roommates", "studio", "1br", "2br", "3br"],
    "room_occupancy": ["single"],
    "budget_per_bedroom": 2000,
    "locations": ["primary", "nearby"],
}

# Start URLs for one-time interactive logins (`--login <source>`).
LOGIN_URLS = {
    "portal": "",
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load_env() -> None:
    """Load simple KEY=VALUE pairs from .env without adding a dependency."""
    path = HERE / ".env"
    if not path.exists():
        return
    for raw_line in path.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_config() -> dict:
    load_env()
    with open(HERE / "config.toml", "rb") as f:
        cfg = tomllib.load(f)
    local_path = HERE / "config.local.toml"
    if local_path.exists():
        with open(local_path, "rb") as f:
            cfg = _deep_merge(cfg, tomllib.load(f))
    webhook = os.environ.get("SLACK_WEBHOOK_URL")
    if webhook:
        cfg.setdefault("notify", {})["slack_webhook"] = webhook
    notify_cfg = cfg.setdefault("notify", {})
    email_cfg = notify_cfg.setdefault("email", {})
    env_map = {
        "EMAIL_RECIPIENTS": "recipients",
        "SMTP_HOST": "smtp_host",
        "SMTP_PORT": "smtp_port",
        "SMTP_USERNAME": "smtp_username",
        "SMTP_PASSWORD": "smtp_password",
        "SMTP_FROM": "from_addr",
    }
    for env_key, cfg_key in env_map.items():
        if env_key in os.environ:
            value = os.environ[env_key]
            if cfg_key == "recipients":
                email_cfg[cfg_key] = [
                    item.strip() for item in value.split(",") if item.strip()
                ]
            elif cfg_key == "smtp_port":
                email_cfg[cfg_key] = int(value)
            else:
                email_cfg[cfg_key] = value
    if "SMTP_USE_TLS" in os.environ:
        email_cfg["use_tls"] = os.environ["SMTP_USE_TLS"].lower() not in {
            "0", "false", "no", "off"
        }
    return cfg


def configured_source_modules(cfg: dict) -> list[tuple[str, str, dict]]:
    """Return configured sources in stable order as (name, module_path, cfg)."""
    sources_cfg = cfg.get("sources", {})
    names = list(BUILTIN_SOURCE_MODULES)
    names.extend(sorted(name for name in sources_cfg if name not in BUILTIN_SOURCE_MODULES))
    out: list[tuple[str, str, dict]] = []
    for name in names:
        src_cfg = dict(sources_cfg.get(name, {}))
        mod_path = str(src_cfg.get("module") or BUILTIN_SOURCE_MODULES.get(name, "")).strip()
        if not mod_path:
            if src_cfg.get("enabled"):
                log.error("%s enabled but no module configured", name)
            continue
        out.append((name, mod_path, src_cfg))
    return out


def print_source_status(cfg: dict) -> None:
    for name, mod_path, src_cfg in configured_source_modules(cfg):
        status = "enabled" if src_cfg.get("enabled") else "disabled"
        cadence = src_cfg.get("interval_hours", "-")
        print(f"{name:20} {status:8} every {cadence}h  {mod_path}")


def post_picker_after_results() -> None:
    """Post the interactive picker after a Slack result message, if configured."""
    if os.environ.get("SLACK_PICKER_AFTER_RESULTS", "true").lower() in {
        "0",
        "false",
        "no",
        "off",
    }:
        return
    if not os.environ.get("SLACK_BOT_TOKEN") or not os.environ.get("SLACK_APP_TOKEN"):
        log.debug("Slack picker not posted: bot/app token not configured")
        return
    try:
        subprocess.run(
            [sys.executable, str(HERE / "slack_bot.py"), "--post-picker"],
            cwd=HERE,
            check=True,
            timeout=30,
        )
    except Exception as e:
        log.warning("failed to post Slack picker after results: %s", e)


def fetch_source_listings(
    cfg: dict,
    search: dict,
    *,
    force: bool,
    record_runs: bool,
) -> list:
    now = time.time()
    all_listings = []
    for name, mod_path, src_cfg in configured_source_modules(cfg):
        if not src_cfg.get("enabled"):
            continue
        interval = float(src_cfg.get("interval_hours", 1))
        if not (force or store.is_due(name, interval, now)):
            log.debug("%s: not due yet (every %gh)", name, interval)
            continue
        src_cfg = dict(src_cfg)
        src_cfg["_source_name"] = name
        beds = wanted_bedrooms(search)
        src_cfg["_price_caps"] = {
            bed: stretch_cap_for_bedrooms(search, bed)
            for bed in beds
        }
        src_cfg["_bedrooms"] = beds
        src_cfg["_housing_types"] = normalized_housing_types(search)
        try:
            mod = importlib.import_module(mod_path)
            found = mod.fetch_listings(src_cfg)
            log.info("%s: %d listings", name, len(found))
            all_listings.extend(found)
            if record_runs:
                store.record_run(name, now)
        except Exception as e:
            log.error("%s failed: %s", name, e)
    return all_listings


def send_daily_email_digest(cfg: dict) -> int:
    email_cfg = cfg.get("notify", {}).get("email", {})
    days = int(email_cfg.get("daily_recent_days", 2))
    max_items = int(email_cfg.get("daily_max_items_per_group", 15))
    inventory = store.recent_observed_listings(days)
    groups = []
    for title, prefs in DAILY_EMAIL_GROUPS:
        group_cfg = apply_preferences(cfg, prefs)
        search = group_cfg["search"]
        search["region"] = search.get("region", {})
        matches = [listing for listing in inventory if is_good_deal(listing, search)]
        groups.append((title, ranked_listings(matches, search)))

    notify.send_email_daily_digest(groups, email_cfg, max_items=max_items)
    return 0


def run(
    dry_run: bool = False,
    seed: bool = False,
    digest: bool = False,
    best: bool = False,
    scrape_only: bool = False,
    email_period: str = "",
    email_daily: bool = False,
) -> int:
    cfg = load_config()
    search = cfg["search"]
    # filters.py reads region from inside search:
    search["region"] = cfg["search"].get("region", {})
    notify_cfg = cfg.get("notify", {})

    if email_daily:
        return send_daily_email_digest(cfg)

    if email_period:
        days = 7 if email_period == "week" else 30
        max_key = "weekly_max_items" if email_period == "week" else "monthly_max_items"
        listings = ranked_listings(store.recent_matched_listings(days), search)
        notify.send_email_best_of(
            listings,
            notify_cfg.get("email", {}),
            email_period,
            max_items=int(notify_cfg.get("email", {}).get(max_key, 25)),
        )
        return 0

    inventory_cfg = apply_preferences(cfg, SHARED_INVENTORY_PREFS)
    inventory_search = inventory_cfg["search"]
    inventory_search["region"] = inventory_search.get("region", {})
    all_listings = fetch_source_listings(
        inventory_cfg,
        inventory_search,
        force=dry_run or digest or scrape_only,
        record_runs=not dry_run,
    )

    good = [l for l in all_listings if is_good_deal(l, search)]
    log.info("%d good deals (of %d total)", len(good), len(all_listings))

    if dry_run:
        ranked = ranked_listings(good, search)
        listings = ranked[:1] if best else ranked
        for l in listings:
            log.info("DEAL  %s | $%s | %sBR | %s | %s",
                     l.title, l.price, l.bedrooms, l.location, l.url)
        return 0

    store.record_listings(all_listings, {listing.key for listing in good})
    fresh = ranked_listings(store.peek_new(good), search)

    if scrape_only:
        log.info(
            "scrape-only recorded %d observed listing(s), %d matching current search",
            len(all_listings),
            len(good),
        )
        return 0

    if seed:
        # Record current matches as seen but don't alert — avoids flooding Slack
        # with every existing listing on the very first run.
        store.mark_seen(fresh)
        log.info("seeded %d current matches as already-seen (no alerts sent)",
                 len(fresh))
        return 0

    if best:
        sent = fresh[:1]
        notify.send_best(sent, notify_cfg.get("slack_webhook", ""))
        if sent and notify_cfg.get("slack_webhook", ""):
            post_picker_after_results()
        store.mark_seen(sent)
        return 0

    if digest:
        digest_max = int(notify_cfg.get("digest_max_items", 15))
        digest_matches = ranked_listings(good, search)
        sent = notify.send_digest(
            digest_matches,
            notify_cfg.get("slack_webhook", ""),
            max_items=digest_max,
            new_keys={listing.key for listing in fresh},
        )
        if sent and notify_cfg.get("slack_webhook", ""):
            post_picker_after_results()
        store.mark_seen(sent)
        return 0

    # Safety cap so a surge (or first run) can't fire hundreds of messages. Only
    # the ones we actually send get marked seen; the rest stay new for next run.
    cap = min(int(notify_cfg.get("max_per_run", 25)), 24)
    if len(fresh) > cap:
        log.warning("%d new matches exceeds max_per_run=%d; sending %d now, "
                    "rest will follow on later runs", len(fresh), cap, cap)
        fresh = fresh[:cap]

    notify.send(fresh, notify_cfg.get("slack_webhook", ""))
    if fresh and notify_cfg.get("slack_webhook", ""):
        post_picker_after_results()
    store.mark_seen(fresh)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="find and print matches without recording or posting")
    ap.add_argument("--seed", action="store_true",
                    help="mark current matches as seen without alerting "
                         "(run once before going live to avoid a first-run flood)")
    ap.add_argument("--digest", action="store_true",
                    help="send one summary digest instead of per-listing alerts")
    ap.add_argument("--best", action="store_true",
                    help="send only the single top-ranked fresh listing")
    ap.add_argument("--scrape-only", action="store_true",
                    help="fetch sources and update observed inventory without posting or marking seen")
    ap.add_argument("--email-weekly", action="store_true",
                    help="email the top-ranked matches observed in the last 7 days")
    ap.add_argument("--email-monthly", action="store_true",
                    help="email the top-ranked matches observed in the last 30 days")
    ap.add_argument("--email-daily", action="store_true",
                    help="email a daily grouped digest from recent observed listings")
    ap.add_argument("--make-room-post", metavar="URL",
                    help="generate platform-specific room-offer drafts from a listing URL")
    ap.add_argument("--login", metavar="SOURCE", choices=sorted(LOGIN_URLS),
                    help="open a browser to log in once and save the session "
                         f"(sources: {', '.join(sorted(LOGIN_URLS))})")
    ap.add_argument("--list-sources", action="store_true",
                    help="show configured source modules and whether they are enabled")
    ap.add_argument("--test-source", metavar="SOURCE",
                    help="fetch one source with current config and print listing count")
    ap.add_argument("--verbose", "-v", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    if args.login:
        login_url = ""
        if args.login == "portal":
            login_url = (
                load_config()
                .get("sources", {})
                .get("gated_portal", {})
                .get("login_url", "")
            )
        login_url = login_url or LOGIN_URLS[args.login]
        if not login_url:
            ap.error("set sources.gated_portal.login_url before using --login portal")
        import browser
        browser.interactive_login(args.login, login_url)
        return 0
    if args.list_sources:
        print_source_status(load_config())
        return 0
    if args.test_source:
        cfg = load_config()
        search = cfg["search"]
        modules = {
            name: (mod_path, src_cfg)
            for name, mod_path, src_cfg in configured_source_modules(cfg)
        }
        if args.test_source not in modules:
            ap.error(f"unknown source {args.test_source!r}; run --list-sources")
        mod_path, src_cfg = modules[args.test_source]
        src_cfg = dict(src_cfg)
        src_cfg["_source_name"] = args.test_source
        beds = wanted_bedrooms(search)
        src_cfg["_price_caps"] = {
            bed: stretch_cap_for_bedrooms(search, bed)
            for bed in beds
        }
        src_cfg["_bedrooms"] = beds
        src_cfg["_housing_types"] = normalized_housing_types(search)
        mod = importlib.import_module(mod_path)
        listings = mod.fetch_listings(src_cfg)
        print(f"{args.test_source}: {len(listings)} listing(s)")
        for listing in listings[:10]:
            price = f"${listing.price:,}" if listing.price is not None else "price n/a"
            print(f"- {price} | {listing.bedrooms}BR | {listing.title} | {listing.url}")
        return 0
    run_modes = [
        args.seed,
        args.digest,
        args.best,
        args.scrape_only,
        args.email_weekly,
        args.email_monthly,
        args.email_daily,
    ]
    if sum(bool(item) for item in run_modes) > 1:
        ap.error(
            "choose only one of --seed, --digest, --best, --scrape-only, "
            "--email-daily, --email-weekly, or --email-monthly"
        )
    if args.dry_run and args.scrape_only:
        ap.error("--scrape-only cannot be combined with --dry-run")
    if args.make_room_post:
        cfg = load_config()
        post_dir = room_post.make_room_post(
            args.make_room_post,
            cfg.get("room_post", {}),
            HERE / "posts",
        )
        log.info("created room post drafts in %s", post_dir)
        return 0

    return run(
        dry_run=args.dry_run,
        seed=args.seed,
        digest=args.digest,
        best=args.best,
        scrape_only=args.scrape_only,
        email_daily=args.email_daily,
        email_period="week" if args.email_weekly else "month" if args.email_monthly else "",
    )


if __name__ == "__main__":
    raise SystemExit(main())
