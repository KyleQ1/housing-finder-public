# AGENTS.md

## Project Purpose

This repo is a configurable Python housing-finder bot. It scans enabled rental
listing sources, normalizes results into `core.Listing`, filters for configured
bedroom/price/location preferences, dedupes seen listings in SQLite, and sends
new matches to Slack and optional email digests.

The public repo should stay location-neutral. Put exact market URLs, private
portal URLs, credentials, exclusions, saved sessions, and deployment host
details in ignored local files or private docs.

## Main Files

- `finder.py` is the main entrypoint and orchestration layer.
- `config.toml` is the committed example config.
- `config.local.toml` is ignored and should hold private/local overrides.
- `core.py` defines `Listing` and stdlib fetch/parsing helpers.
- `filters.py` implements matching and ranking.
- `store.py` owns SQLite persistence.
- `notify.py` sends Slack and SMTP email notifications.
- `slack_bot.py` runs the optional Slack Socket Mode picker.
- `preferences.py` maps Slack/user-selected options into search config.
- `room_post.py` writes draft room-offer posts under ignored `posts/`.
- `browser.py` contains Playwright/CloakBrowser helpers and saved-session
  handling for browser-backed sources.
- `sources/craigslist.py`, `sources/zillow.py`, `sources/leasing.py`, and
  `sources/gated_portal.py` are configurable source modules.
- `sources/example_source.py` is the copyable starter source.
- `scripts/new_source.py` scaffolds a new source module.
- `docs/sources.md` documents the source contract.
- `docs/slack.md` documents Slack setup and verification.
- `docs/email.md` documents SMTP setup and verification.
- `deploy/systemd/user/` contains user-level systemd units/timers.
- `docs/server.md` documents generic deployment.

## Environment

Use Python 3.11+ through the project virtualenv:

```bash
./.venv/bin/python finder.py --dry-run
./.venv/bin/python finder.py --best
./.venv/bin/python finder.py --digest
./.venv/bin/python finder.py --scrape-only
./.venv/bin/python finder.py --email-daily
./.venv/bin/python finder.py --email-weekly
./.venv/bin/python finder.py --email-monthly
./.venv/bin/python finder.py --make-room-post "https://listing-url"
./.venv/bin/python slack_bot.py
./.venv/bin/python finder.py -v
```

Browser-backed sources need:

```bash
./.venv/bin/pip install -r requirements.txt
./.venv/bin/python -m playwright install chromium
./.venv/bin/python -c "import cloakbrowser; cloakbrowser.ensure_binary()"
```

Authenticated portal login is interactive:

```bash
./.venv/bin/python finder.py --login portal
```

Set `sources.gated_portal.login_url` and `sources.gated_portal.search_url` in
`config.local.toml` before enabling that source.

## Source Contract

Each source module in `sources/` should expose:

```python
def fetch_listings(cfg: dict) -> list[Listing]:
    ...
```

Rules:

- Return normalized `core.Listing` objects only.
- Set `source` to the configured source key.
- Use a stable per-source `id`; dedupe uses `f"{source}:{id}"`.
- Fill `price` as integer monthly rent in dollars, or `None` if unknown.
- Fill `bedrooms` as integer, `0` for studio, or `None` if unknown.
- Fill `housing_type` when known. Use `roommates` for room/share listings and
  `apartment` for whole-unit rentals.
- Isolate individual source failures where practical.
- Register new sources with `module = "sources.<name>"` in config. Built-in
  source names are listed in `BUILTIN_SOURCE_MODULES`, but custom sources do
  not need finder changes.

Private, location-specific source modules should live under ignored
`sources/private/` or `sources/local/` and should not be committed to the public
repo.

## Local State And Secrets

Do not treat these as source files:

- `.env`
- `config.local.toml`
- `.venv/`
- `__pycache__/`
- `sources/__pycache__/`
- `store.sqlite`
- `finder.log`
- `.secrets/`
- `posts/`
- `reports/`
- `sources/private*/`
- `sources/local*/`

`.secrets/` may contain browser storage-state cookies for authenticated
sources. Never print or copy those values into docs, logs, commits, or chat.

`.env` can contain `SLACK_WEBHOOK_URL`, `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`,
`EMAIL_RECIPIENTS`, `SMTP_USERNAME`, and `SMTP_PASSWORD`. Treat credentials and
webhooks as secret wherever they appear.

Verification scripts should not send messages by default. `scripts/check_slack.py`
only posts with `--send-test`; `scripts/check_email.py` only sends with
`--send-test`.

## Development Notes

- Prefer stdlib for simple sources.
- Only import Playwright/CloakBrowser inside browser-specific code paths.
- Keep filtering, dedupe, and notifications centralized.
- Keep preference and ranking logic in `filters.py`.
- Slack and email should filter the same observed listing pool in `store.sqlite`.
- Use `search.exclusions.url_contains` for explicit known-bad listing IDs/URLs.
- Interactive Slack picker results should use `recent_observed_listings()`.
- Do not mark listings seen from interactive picker clicks.
- Use `--dry-run` while developing scrapers.
- Use `--seed` only when intentionally skipping the current backlog.
- If changing persistence in `store.py`, preserve the separation between
  `peek_new()` and `mark_seen()`.
- If changing source cadence, failed sources should not be recorded as
  successfully run.
- For browser scraping, prefer structured embedded data over fragile DOM cards.
