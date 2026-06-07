#!/usr/bin/env python3
"""Validate Slack setup, optionally sending explicit test messages."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import finder

WEBHOOK_RE = re.compile(r"^https://hooks\.slack\.com/services/[A-Za-z0-9/_-]+$")


def _post_json(url: str, payload: dict, headers: dict | None = None) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = resp.read().decode("utf-8", errors="replace")
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return {"ok": body.strip() == "ok", "body": body}


def _get_json(url: str, token: str) -> dict:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _require(value: str, name: str) -> str:
    if not value:
        raise SystemExit(f"{name} is not set")
    if value.startswith("<") and value.endswith(">"):
        raise SystemExit(f"{name} still looks like a placeholder")
    return value


def validate_webhook() -> None:
    webhook = _require(os.environ.get("SLACK_WEBHOOK_URL", "").strip(), "SLACK_WEBHOOK_URL")
    if not WEBHOOK_RE.match(webhook):
        raise SystemExit("SLACK_WEBHOOK_URL does not look like a Slack webhook URL")
    print("Webhook config: ok")


def validate_bot_tokens() -> None:
    bot_token = _require(os.environ.get("SLACK_BOT_TOKEN", "").strip(), "SLACK_BOT_TOKEN")
    app_token = _require(os.environ.get("SLACK_APP_TOKEN", "").strip(), "SLACK_APP_TOKEN")
    bot_prefix = "xox" + "b-"
    app_prefix = "x" + "app-"
    if not bot_token.startswith(bot_prefix):
        raise SystemExit("SLACK_BOT_TOKEN does not look like a bot token")
    if not app_token.startswith(app_prefix):
        raise SystemExit("SLACK_APP_TOKEN does not look like an app token")
    print("Bot token config: ok")


def _channel_id_from_name(token: str, name: str) -> str:
    cursor = ""
    while True:
        url = "https://slack.com/api/conversations.list?" + urllib.parse.urlencode(
            {
                "types": "public_channel,private_channel",
                "limit": 200,
                "cursor": cursor,
            }
        )
        result = _get_json(url, token)
        if not result.get("ok"):
            raise SystemExit(f"channel lookup failed: {result.get('error', result)}")
        for channel in result.get("channels", []):
            if channel.get("name") == name:
                return str(channel.get("id"))
        cursor = result.get("response_metadata", {}).get("next_cursor", "")
        if not cursor:
            break
    raise SystemExit(f"channel {name!r} not found; set SLACK_PICKER_CHANNEL_ID")


def api_check_bot() -> None:
    token = _require(os.environ.get("SLACK_BOT_TOKEN", "").strip(), "SLACK_BOT_TOKEN")
    result = _get_json("https://slack.com/api/auth.test", token)
    if not result.get("ok"):
        raise SystemExit(f"bot auth failed: {result.get('error', result)}")
    channel = os.environ.get("SLACK_PICKER_CHANNEL_ID", "").strip()
    if channel:
        print("Bot auth: ok")
        print("Picker channel config: channel ID set")
        return
    name = os.environ.get("SLACK_PICKER_CHANNEL", "housing-finder").strip().lstrip("#")
    channel = _channel_id_from_name(token, name)
    print("Bot auth: ok")
    print(f"Picker channel lookup: ok ({channel})")


def send_webhook_test() -> None:
    validate_webhook()
    result = _post_json(
        os.environ["SLACK_WEBHOOK_URL"].strip(),
        {"text": "housing-finder Slack webhook test"},
    )
    if result.get("ok") is False:
        raise SystemExit(f"webhook test failed: {result}")
    print("Webhook test sent.")


def send_bot_test() -> None:
    validate_bot_tokens()
    token = os.environ["SLACK_BOT_TOKEN"].strip()
    channel = os.environ.get("SLACK_PICKER_CHANNEL_ID", "").strip()
    if not channel:
        name = os.environ.get("SLACK_PICKER_CHANNEL", "housing-finder").strip().lstrip("#")
        channel = _channel_id_from_name(token, name)
    result = _post_json(
        "https://slack.com/api/chat.postMessage",
        {"channel": channel, "text": "housing-finder Slack bot test"},
        {"Authorization": f"Bearer {token}"},
    )
    if not result.get("ok"):
        raise SystemExit(f"bot test failed: {result.get('error', result)}")
    print(f"Bot test sent to {channel}.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--webhook", action="store_true", help="validate webhook config")
    parser.add_argument("--bot", action="store_true", help="validate bot/app token config")
    parser.add_argument("--api", action="store_true", help="call Slack API without posting messages")
    parser.add_argument("--send-test", action="store_true", help="send actual Slack test message(s)")
    args = parser.parse_args()
    finder.load_env()

    if not args.webhook and not args.bot:
        args.webhook = True
        args.bot = True

    if args.send_test:
        if args.webhook:
            send_webhook_test()
        if args.bot:
            send_bot_test()
        return 0

    if args.webhook:
        validate_webhook()
    if args.bot:
        validate_bot_tokens()
        if args.api:
            api_check_bot()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
