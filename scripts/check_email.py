#!/usr/bin/env python3
"""Validate email setup, optionally checking SMTP login or sending a test."""
from __future__ import annotations

import argparse
import os
import re
import smtplib
import sys
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import finder

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _email_cfg() -> dict:
    cfg = finder.load_config()
    return cfg.get("notify", {}).get("email", {})


def _recipients(email_cfg: dict) -> list[str]:
    raw = email_cfg.get("recipients", [])
    if isinstance(raw, str):
        raw = raw.split(",")
    return [str(addr).strip() for addr in raw if str(addr).strip()]


def _settings(email_cfg: dict) -> dict:
    username = str(email_cfg.get("smtp_username", "")).strip()
    return {
        "recipients": _recipients(email_cfg),
        "host": str(email_cfg.get("smtp_host", "smtp.gmail.com")).strip(),
        "port": int(email_cfg.get("smtp_port", 587)),
        "username": username,
        "password": str(email_cfg.get("smtp_password", "")),
        "from_addr": str(email_cfg.get("from_addr", "")).strip() or username,
        "use_tls": bool(email_cfg.get("use_tls", True)),
    }


def _require(value: str | list, name: str) -> None:
    if not value:
        raise SystemExit(f"{name} is not set")
    if isinstance(value, str) and value.startswith("<") and value.endswith(">"):
        raise SystemExit(f"{name} still looks like a placeholder")


def validate_email_config() -> dict:
    settings = _settings(_email_cfg())
    _require(settings["recipients"], "EMAIL_RECIPIENTS")
    _require(settings["host"], "SMTP_HOST")
    _require(str(settings["port"]), "SMTP_PORT")
    _require(settings["from_addr"], "SMTP_FROM or SMTP_USERNAME")
    for addr in [*settings["recipients"], settings["from_addr"]]:
        if not EMAIL_RE.match(addr):
            raise SystemExit(f"invalid email address: {addr}")
    if settings["username"] or settings["password"]:
        _require(settings["username"], "SMTP_USERNAME")
        _require(settings["password"], "SMTP_PASSWORD")
    print("Email config: ok")
    print(f"Recipients: {len(settings['recipients'])}")
    print(f"SMTP: {settings['host']}:{settings['port']} tls={settings['use_tls']}")
    return settings


def smtp_login_check(settings: dict) -> None:
    _require(settings["username"], "SMTP_USERNAME")
    _require(settings["password"], "SMTP_PASSWORD")
    with smtplib.SMTP(settings["host"], settings["port"], timeout=30) as smtp:
        if settings["use_tls"]:
            smtp.starttls()
        smtp.login(settings["username"], settings["password"])
    print("SMTP login: ok")


def send_test(settings: dict) -> None:
    _require(settings["username"], "SMTP_USERNAME")
    _require(settings["password"], "SMTP_PASSWORD")
    msg = EmailMessage()
    msg["Subject"] = "housing-finder email test"
    msg["From"] = settings["from_addr"]
    msg["To"] = ", ".join(settings["recipients"])
    msg.set_content("housing-finder email test")
    with smtplib.SMTP(settings["host"], settings["port"], timeout=30) as smtp:
        if settings["use_tls"]:
            smtp.starttls()
        smtp.login(settings["username"], settings["password"])
        smtp.send_message(msg)
    print("Email test sent.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--smtp-login", action="store_true", help="connect and log in, but do not send email")
    parser.add_argument("--send-test", action="store_true", help="send an actual test email")
    args = parser.parse_args()
    finder.load_env()
    settings = validate_email_config()
    if args.smtp_login:
        smtp_login_check(settings)
    if args.send_test:
        send_test(settings)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
