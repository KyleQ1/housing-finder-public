#!/usr/bin/env python3
"""Slack Socket Mode bot for interactive housing-finder preferences."""
from __future__ import annotations

import logging
import argparse
import os
import threading
import time

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

import finder
import notify
import store
from filters import is_good_deal, ranked_listings
from preferences import (
    HOUSING_GROUP_OPTIONS,
    LEASE_OPTIONS,
    ROOM_OCCUPANCY_OPTIONS,
    apply_preferences,
    location_options,
    normalize_prefs,
    preference_summary,
)

log = logging.getLogger("housing-finder-slack")

RECENT_DAYS = 14
DEFAULT_PICKER_CHANNEL = "housing-finder"
BUDGET_OPTIONS = {
    "1500": "$1,500/bedroom",
    "1800": "$1,800/bedroom",
    "2000": "$2,000/bedroom",
    "2300": "$2,300/bedroom",
    "2500": "$2,500/bedroom",
    "3000": "$3,000/bedroom",
}


def _option(value: str, label: str) -> dict:
    return {"text": {"type": "plain_text", "text": label}, "value": value}


def _options(items: dict[str, str]) -> list[dict]:
    return [_option(value, label) for value, label in items.items()]


def _initial_option(items: dict[str, str], value: str) -> dict:
    return _option(value, items[value])


def _initial_multi(items: dict[str, str], values: list[str]) -> list[dict]:
    return [_option(value, items[value]) for value in values if value in items]


def _budget_value(budget: int) -> str:
    value = str(budget)
    if value in BUDGET_OPTIONS:
        return value
    closest = min(BUDGET_OPTIONS, key=lambda item: abs(int(item) - budget))
    return closest


def _picker_blocks(raw_prefs: dict | None = None, cfg: dict | None = None) -> list[dict]:
    prefs = normalize_prefs(raw_prefs, cfg)
    locations = location_options(cfg)
    budget = _budget_value(prefs["budget_per_bedroom"])
    return [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "Housing picker"},
        },
        {
            "type": "section",
            "block_id": "picker_lease",
            "text": {"type": "mrkdwn", "text": "*Lease*"},
            "accessory": {
                "type": "static_select",
                "action_id": "picker_select",
                "options": _options(LEASE_OPTIONS),
                "initial_option": _initial_option(LEASE_OPTIONS, prefs["lease"]),
            },
        },
        {
            "type": "section",
            "block_id": "picker_housing_groups",
            "text": {"type": "mrkdwn", "text": "*Housing*"},
            "accessory": {
                "type": "multi_static_select",
                "action_id": "picker_select",
                "options": _options(HOUSING_GROUP_OPTIONS),
                "initial_options": _initial_multi(
                    HOUSING_GROUP_OPTIONS, prefs["housing_groups"]
                ),
            },
        },
        {
            "type": "section",
            "block_id": "picker_room_occupancy",
            "text": {"type": "mrkdwn", "text": "*Room occupancy*"},
            "accessory": {
                "type": "multi_static_select",
                "action_id": "picker_select",
                "options": _options(ROOM_OCCUPANCY_OPTIONS),
                "initial_options": _initial_multi(
                    ROOM_OCCUPANCY_OPTIONS, prefs["room_occupancy"]
                ),
            },
        },
        {
            "type": "section",
            "block_id": "picker_budget",
            "text": {"type": "mrkdwn", "text": "*Budget*"},
            "accessory": {
                "type": "static_select",
                "action_id": "picker_select",
                "options": _options(BUDGET_OPTIONS),
                "initial_option": _initial_option(BUDGET_OPTIONS, budget),
            },
        },
        {
            "type": "section",
            "block_id": "picker_locations",
            "text": {"type": "mrkdwn", "text": "*Locations*"},
            "accessory": {
                "type": "multi_static_select",
                "action_id": "picker_select",
                "options": _options(locations),
                "initial_options": _initial_multi(
                    locations, prefs["locations"]
                ),
            },
        },
        {
            "type": "actions",
            "block_id": "picker_actions",
            "elements": [
                {
                    "type": "button",
                    "action_id": "picker_post",
                    "text": {"type": "plain_text", "text": "Post matches"},
                    "style": "primary",
                    "value": "digest",
                },
            ],
        },
    ]


def _parse_picker_state(state: dict, cfg: dict) -> dict:
    values = state.get("values", {})

    def selected(block_id: str, default: str) -> str:
        item = values.get(block_id, {}).get("picker_select", {})
        option = item.get("selected_option")
        return option.get("value") if option else default

    def selected_multi(block_id: str, default: list[str]) -> list[str]:
        item = values.get(block_id, {}).get("picker_select", {})
        selected_options = item.get("selected_options") or []
        return [option["value"] for option in selected_options] or default

    location_defaults = list(location_options(cfg))
    return normalize_prefs({
        "lease": selected("picker_lease", "all"),
        "housing_groups": selected_multi("picker_housing_groups", ["studio", "1br", "2br"]),
        "room_occupancy": selected_multi("picker_room_occupancy", ["single"]),
        "budget_per_bedroom": int(selected("picker_budget", "2000")),
        "locations": selected_multi("picker_locations", location_defaults),
    }, cfg)


def _digest_blocks_for_prefs(prefs: dict, limit: int) -> list[dict]:
    cfg = apply_preferences(finder.load_config(), prefs)
    search = cfg["search"]
    listings = store.recent_observed_listings(RECENT_DAYS)
    matches = [listing for listing in listings if is_good_deal(listing, search)]
    ranked = ranked_listings(matches, search)
    shown = ranked[:limit]

    blocks = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "Housing matches"},
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"{len(matches)} match(es) from the last {RECENT_DAYS} days. "
                    f"Showing top {len(shown)}.\n"
                    f"```{preference_summary(prefs, cfg)}```"
                ),
            },
        },
    ]
    if not shown:
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "No matches yet. Try a wider selection in the picker.",
            },
        })
        return blocks
    for listing in shown:
        blocks.append({
            "type": "section",
            "text": {"type": "mrkdwn", "text": notify.format_slack_listing(listing)},
        })
    return blocks


def _post_picker_digest_async(
    client,
    user_id: str,
    channel_id: str,
    prefs: dict,
    limit: int,
) -> None:
    try:
        client.chat_postMessage(
            channel=channel_id,
            blocks=_digest_blocks_for_prefs(prefs, limit),
            text="Housing matches",
        )
        client.chat_postMessage(
            channel=channel_id,
            blocks=_picker_blocks(prefs, finder.load_config()),
            text="Housing picker",
        )
    except Exception:
        log.exception("failed to post picker digest")
        client.chat_postEphemeral(
            channel=channel_id,
            user=user_id,
            text="Housing picker failed. Check the bot logs on the server.",
        )


def _configured_picker_channel(client) -> str | None:
    channel_id = os.environ.get("SLACK_PICKER_CHANNEL_ID", "").strip()
    if channel_id:
        return channel_id

    channel_name = (
        os.environ.get("SLACK_PICKER_CHANNEL", DEFAULT_PICKER_CHANNEL)
        .strip()
        .lstrip("#")
    )
    if not channel_name:
        return None
    try:
        cursor = None
        while True:
            resp = client.conversations_list(
                types="public_channel,private_channel",
                limit=200,
                cursor=cursor,
            )
            for channel in resp.get("channels", []):
                if channel.get("name") == channel_name:
                    return channel.get("id")
            cursor = resp.get("response_metadata", {}).get("next_cursor")
            if not cursor:
                break
    except Exception:
        log.exception(
            "failed to find Slack picker channel by name; set SLACK_PICKER_CHANNEL_ID"
        )
    return None


def _post_startup_picker_async(client) -> None:
    if os.environ.get("SLACK_PICKER_AUTO_POST", "true").lower() in {
        "0",
        "false",
        "no",
        "off",
    }:
        return
    # Give Socket Mode a moment to establish before the first channel post.
    time.sleep(2)
    channel_id = _configured_picker_channel(client)
    if not channel_id:
        log.warning("no Slack picker channel found; set SLACK_PICKER_CHANNEL_ID")
        return
    try:
        client.chat_postMessage(
            channel=channel_id,
            blocks=_picker_blocks(cfg=finder.load_config()),
            text="Housing picker",
        )
        log.info("posted startup housing picker to %s", channel_id)
    except Exception:
        log.exception("failed to post startup housing picker")


def post_picker_once() -> int:
    finder.load_env()
    app = create_app()
    channel_id = _configured_picker_channel(app.client)
    if not channel_id:
        log.warning("no Slack picker channel found; set SLACK_PICKER_CHANNEL_ID")
        return 1
    try:
        app.client.chat_postMessage(
            channel=channel_id,
            blocks=_picker_blocks(cfg=finder.load_config()),
            text="Housing picker",
        )
        log.info("posted housing picker to %s", channel_id)
        return 0
    except Exception:
        log.exception("failed to post housing picker")
        return 1


def create_app() -> App:
    finder.load_env()
    bot_token = os.environ.get("SLACK_BOT_TOKEN")
    app_token = os.environ.get("SLACK_APP_TOKEN")
    if not bot_token or not app_token:
        raise SystemExit("SLACK_BOT_TOKEN and SLACK_APP_TOKEN are required")

    app = App(token=bot_token)

    @app.action("picker_select")
    def handle_picker_select(ack):
        ack()

    @app.action("picker_post")
    def handle_picker_post(ack, body, client):
        ack()
        user_id = body["user"]["id"]
        channel_id = body["channel"]["id"]
        limit = 15
        cfg = finder.load_config()
        prefs = _parse_picker_state(body.get("state", {}), cfg)
        store.save_slack_user_prefs(user_id, prefs)
        client.chat_postEphemeral(
            channel=channel_id,
            user=user_id,
            text="Posting the selected housing digest.",
        )
        threading.Thread(
            target=_post_picker_digest_async,
            args=(client, user_id, channel_id, prefs, limit),
            daemon=True,
        ).start()

    return app


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--post-picker",
        action="store_true",
        help="post one picker to the configured Slack channel and exit",
    )
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    finder.load_env()
    if args.post_picker:
        return post_picker_once()
    app = create_app()
    threading.Thread(
        target=_post_startup_picker_async,
        args=(app.client,),
        daemon=True,
    ).start()
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
