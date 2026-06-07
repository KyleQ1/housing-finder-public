"""Send matched listings to Slack/email, or print when not configured."""
from __future__ import annotations

import html
import json
import logging
import smtplib
from email.message import EmailMessage
import urllib.request

from core import Listing
from filters import lease_term_for

log = logging.getLogger("housing-finder")


def _line(lst: Listing, *, is_new: bool = False) -> str:
    price = f"${lst.price:,}/mo" if lst.price is not None else "price n/a"
    beds = (
        "studio" if lst.bedrooms == 0
        else f"{lst.bedrooms}BR" if lst.bedrooms is not None
        else "?BR"
    )
    loc = f" — {lst.location}" if lst.location else ""
    extra = []
    if lst.lease_term and lst.lease_term != "unknown":
        extra.append(lst.lease_term.replace("_", "-"))
    if lst.availability:
        extra.append(f"avail {lst.availability}")
    suffix = f" · {' · '.join(extra)}" if extra else ""
    marker = "`NEW` " if is_new else ""
    return f"{marker}*<{lst.url}|{lst.title}>*\n{price} · {beds} · _{lst.source}_{loc}{suffix}"


def format_slack_listing(lst: Listing) -> str:
    return _line(lst)


def _plain_line(lst: Listing) -> str:
    price = f"${lst.price:,}/mo" if lst.price is not None else "price n/a"
    beds = (
        "studio" if lst.bedrooms == 0
        else f"{lst.bedrooms}BR" if lst.bedrooms is not None
        else "?BR"
    )
    extra = []
    if lst.lease_term and lst.lease_term != "unknown":
        extra.append(lst.lease_term.replace("_", "-"))
    if lst.availability:
        extra.append(f"avail {lst.availability}")
    details = " | ".join(
        item for item in [price, beds, lst.source, lst.location, *extra] if item
    )
    return f"{lst.title}\n{details}\n{lst.url}"


def _html_line(lst: Listing) -> str:
    price = f"${lst.price:,}/mo" if lst.price is not None else "price n/a"
    beds = (
        "studio" if lst.bedrooms == 0
        else f"{lst.bedrooms}BR" if lst.bedrooms is not None
        else "?BR"
    )
    extra = []
    if lst.lease_term and lst.lease_term != "unknown":
        extra.append(lst.lease_term.replace("_", "-"))
    if lst.availability:
        extra.append(f"avail {lst.availability}")
    details = " | ".join(
        html.escape(str(item))
        for item in [price, beds, lst.source, lst.location, *extra]
        if item
    )
    return (
        "<p>"
        f"<strong><a href=\"{html.escape(lst.url)}\">{html.escape(lst.title)}</a></strong><br>"
        f"{details}"
        "</p>"
    )


def _label_beds(beds: int | None) -> str:
    if beds == 0:
        return "studio"
    if beds is None:
        return "?BR"
    return f"{beds}BR"


def _label_lease(term: str) -> str:
    return {
        "year": "Year leases",
        "month_to_month": "Month-to-month",
        "summer": "Summer/sublets",
        "short_term": "Short-term/sublets",
        "unknown": "Unknown lease term",
    }.get(term or "unknown", term.replace("_", " ").title())


def _digest_bucket(lst: Listing) -> str:
    term = lease_term_for(lst)
    if term in {"month_to_month", "summer", "short_term"}:
        return "month_to_month"
    if term == "unknown":
        text = f"{lst.title} {lst.availability}".lower()
        if any(word in text for word in ("summer", "sublet", "sublease", "short term")):
            return "month_to_month"
    return "year"


def _post_blocks(blocks: list[dict], webhook: str, success_msg: str) -> None:
    payload = json.dumps({"blocks": blocks}).encode("utf-8")
    req = urllib.request.Request(
        webhook, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            resp.read()
        log.info(success_msg)
    except Exception as e:
        log.error("Slack post failed: %s", e)


def _send_or_print_digest_group(
    term: str,
    listings: list[Listing],
    webhook: str,
    max_items: int,
    new_keys: set[str] | None = None,
) -> list[Listing]:
    new_keys = new_keys or set()
    shown = listings[:max_items]
    title = _label_lease(term)
    priced = [lst for lst in listings if lst.price is not None]
    price_line = ""
    if priced:
        price_line = (
            f"\nPrice range: ${min(lst.price for lst in priced):,}-"
            f"${max(lst.price for lst in priced):,}/mo"
        )
    summary = (
        f"*{title}*\n"
        f"{len(listings)} match(es)"
        f"{price_line}\n"
        f"Showing top {len(shown)}."
    )

    if not webhook:
        log.info(summary.replace("\n", " | "))
        for lst in shown:
            log.info("  %s", _line(lst, is_new=lst.key in new_keys).replace("\n", " | "))
        return shown

    blocks = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": title},
        },
        {"type": "section", "text": {"type": "mrkdwn", "text": summary}},
    ]
    for lst in shown:
        blocks.append({"type": "section",
                       "text": {"type": "mrkdwn", "text": _line(
                           lst, is_new=lst.key in new_keys)}})
    _post_blocks(blocks, webhook, f"sent {title} digest with {len(listings)} match(es)")
    return shown


def send(listings: list[Listing], webhook: str) -> None:
    if not listings:
        log.info("no new good deals this run")
        return

    if not webhook:
        log.warning("no slack_webhook set — printing %d match(es):", len(listings))
        for lst in listings:
            log.info("  %s", _line(lst).replace("\n", " | "))
        return

    blocks = [{
        "type": "header",
        "text": {"type": "plain_text",
                 "text": f"🏠 {len(listings)} new housing match(es)"},
    }]
    for lst in listings:
        blocks.append({"type": "section",
                       "text": {"type": "mrkdwn", "text": _line(lst)}})
        blocks.append({"type": "divider"})

    _post_blocks(blocks, webhook, f"sent {len(listings)} match(es) to Slack")


def send_digest(
    listings: list[Listing],
    webhook: str,
    max_items: int = 15,
    new_keys: set[str] | None = None,
) -> list[Listing]:
    if not listings:
        log.info("no new good deals for digest")
        return []

    groups: dict[str, list[Listing]] = {}
    for lst in listings:
        groups.setdefault(_digest_bucket(lst), []).append(lst)
    digest_terms = ["year", "month_to_month"]

    if not webhook:
        log.warning("no slack_webhook set — printing digest:")
    shown_all: list[Listing] = []
    for term in digest_terms:
        if not groups.get(term):
            log.info("no %s matches for digest", _label_lease(term).lower())
            continue
        shown_all.extend(
            _send_or_print_digest_group(
                term,
                groups[term],
                webhook,
                max_items,
                new_keys,
            )
        )
    return shown_all


def send_best(listings: list[Listing], webhook: str) -> None:
    if not listings:
        log.info("no fresh best listing to send")
        return

    listing = listings[0]
    if not webhook:
        log.warning("no slack_webhook set — printing best listing:")
        log.info("  %s", _line(listing).replace("\n", " | "))
        return

    blocks = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "Best housing pick"},
        },
        {"type": "section", "text": {"type": "mrkdwn", "text": _line(listing)}},
    ]
    _post_blocks(blocks, webhook, "sent best listing to Slack")


def _recipients(email_cfg: dict) -> list[str]:
    raw = email_cfg.get("recipients", [])
    if isinstance(raw, str):
        raw = raw.split(",")
    return [str(addr).strip() for addr in raw if str(addr).strip()]


def _email_settings(email_cfg: dict) -> dict:
    username = str(email_cfg.get("smtp_username", "")).strip()
    return {
        "host": str(email_cfg.get("smtp_host", "smtp.gmail.com")).strip(),
        "port": int(email_cfg.get("smtp_port", 587)),
        "username": username,
        "password": str(email_cfg.get("smtp_password", "")),
        "from_addr": str(email_cfg.get("from_addr", "")).strip() or username,
        "use_tls": bool(email_cfg.get("use_tls", True)),
    }


def _email_body(title: str, listings: list[Listing], max_items: int) -> tuple[str, str, list[Listing]]:
    shown = listings[:max_items]
    priced = [lst for lst in listings if lst.price is not None]
    price_line = ""
    if priced:
        price_line = (
            f"Price range: ${min(lst.price for lst in priced):,}-"
            f"${max(lst.price for lst in priced):,}/mo"
        )
    summary = f"{title}\n{len(listings)} match(es)"
    if price_line:
        summary += f"\n{price_line}"
    summary += f"\nShowing top {len(shown)}.\n"

    plain_parts = [summary]
    html_parts = [
        f"<h2>{html.escape(title)}</h2>",
        f"<p>{len(listings)} match(es)<br>",
    ]
    if price_line:
        html_parts.append(f"{html.escape(price_line)}<br>")
    html_parts.append(f"Showing top {len(shown)}.</p>")

    for i, lst in enumerate(shown, start=1):
        plain_parts.append(f"{i}. {_plain_line(lst)}")
        html_parts.append(f"<h3>{i}. {html.escape(lst.title)}</h3>{_html_line(lst)}")

    return "\n\n".join(plain_parts), "\n".join(html_parts), shown


def send_email_best_of(
    listings: list[Listing],
    email_cfg: dict,
    period_label: str,
    max_items: int,
) -> list[Listing]:
    """Send a weekly/monthly best-of email. Returns listings included."""
    title = f"Housing finder best of {period_label}"
    if not listings:
        log.info("no listings for %s email", period_label)
        return []

    recipients = _recipients(email_cfg)
    settings = _email_settings(email_cfg)
    plain, html_body, shown = _email_body(title, listings, max_items)

    if not recipients or not settings["host"] or not settings["from_addr"]:
        log.warning("email not configured — printing %s summary:", period_label)
        log.info(plain.replace("\n", " | "))
        return shown

    msg = EmailMessage()
    msg["Subject"] = title
    msg["From"] = settings["from_addr"]
    msg["To"] = ", ".join(recipients)
    msg.set_content(plain)
    msg.add_alternative(
        "<!doctype html><html><body>"
        f"{html_body}"
        "</body></html>",
        subtype="html",
    )

    try:
        with smtplib.SMTP(settings["host"], settings["port"], timeout=30) as smtp:
            if settings["use_tls"]:
                smtp.starttls()
            if settings["username"]:
                smtp.login(settings["username"], settings["password"])
            smtp.send_message(msg)
        log.info(
            "sent %s email with %d listing(s) to %d recipient(s)",
            period_label,
            len(shown),
            len(recipients),
        )
    except Exception as e:
        log.error("email send failed: %s", e)
    return shown


def send_email_daily_digest(
    groups: list[tuple[str, list[Listing]]],
    email_cfg: dict,
    max_items: int,
) -> list[Listing]:
    """Send a daily grouped email digest. Returns listings included."""
    recipients = _recipients(email_cfg)
    settings = _email_settings(email_cfg)
    title = "Housing finder daily digest"
    shown_all: list[Listing] = []

    plain_parts = [title]
    html_parts = [f"<h2>{html.escape(title)}</h2>"]
    summary_plain = []
    summary_html = ["<ul>"]
    prepared_groups = []
    for idx, (group_title, listings) in enumerate(groups, start=1):
        anchor = f"group-{idx}"
        shown = listings[:max_items]
        priced = [lst for lst in listings if lst.price is not None]
        price_line = ""
        if priced:
            price_line = (
                f"${min(lst.price for lst in priced):,}-"
                f"${max(lst.price for lst in priced):,}/mo"
            )
        summary_plain.append(
            f"- {group_title}: {len(listings)} match(es), showing {len(shown)}"
            f"{f', {price_line}' if price_line else ''}"
        )
        summary_html.append(
            f'<li><a href="#{anchor}">{html.escape(group_title)}</a>: '
            f"{len(listings)} match(es), showing {len(shown)}"
            f"{f', {html.escape(price_line)}' if price_line else ''}</li>"
        )
        prepared_groups.append((anchor, group_title, listings, shown, price_line))
    summary_html.append("</ul>")
    plain_parts.append("Summary\n" + "\n".join(summary_plain))
    html_parts.append("<h3>Summary</h3>")
    html_parts.extend(summary_html)

    for anchor, group_title, listings, shown, price_line in prepared_groups:
        shown_all.extend(shown)
        detail_price_line = f"Price range: {price_line}" if price_line else ""
        plain_parts.append(
            f"{group_title}\n"
            f"{len(listings)} match(es)"
            f"{f' | {detail_price_line}' if detail_price_line else ''}\n"
            f"Showing top {len(shown)}."
        )
        html_parts.append(f'<h3 id="{anchor}">{html.escape(group_title)}</h3>')
        html_parts.append(
            f"<p>{len(listings)} match(es)<br>"
            f"{html.escape(detail_price_line) + '<br>' if detail_price_line else ''}"
            f"Showing top {len(shown)}.</p>"
        )
        if not shown:
            plain_parts.append("No current matches.")
            html_parts.append("<p>No current matches.</p>")
            continue
        for i, lst in enumerate(shown, start=1):
            plain_parts.append(f"{i}. {_plain_line(lst)}")
            html_parts.append(f"<h4>{i}. {html.escape(lst.title)}</h4>{_html_line(lst)}")

    plain = "\n\n".join(plain_parts)
    html_body = "\n".join(html_parts)

    if not recipients or not settings["host"] or not settings["from_addr"]:
        log.warning("email not configured — printing daily digest:")
        log.info(plain.replace("\n", " | "))
        return shown_all

    msg = EmailMessage()
    msg["Subject"] = title
    msg["From"] = settings["from_addr"]
    msg["To"] = ", ".join(recipients)
    msg.set_content(plain)
    msg.add_alternative(
        "<!doctype html><html><body>"
        f"{html_body}"
        "</body></html>",
        subtype="html",
    )

    try:
        with smtplib.SMTP(settings["host"], settings["port"], timeout=30) as smtp:
            if settings["use_tls"]:
                smtp.starttls()
            if settings["username"]:
                smtp.login(settings["username"], settings["password"])
            smtp.send_message(msg)
        log.info(
            "sent daily email with %d listing(s) to %d recipient(s)",
            len(shown_all),
            len(recipients),
        )
    except Exception as e:
        log.error("daily email send failed: %s", e)
    return shown_all
