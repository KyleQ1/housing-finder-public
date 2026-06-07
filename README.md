# housing-finder

A configurable rental-listing bot. It scans enabled sources, normalizes results
into `Listing` objects, filters by budget/bedrooms/location, dedupes seen
listings in SQLite, and can post matches to Slack or send email summaries.

The repo is location-neutral by default. Commit `config.toml` as the shared
example, then put your exact market URLs, location keywords, private portals,
and personal exclusions in ignored `config.local.toml`.

## Install

```bash
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
./.venv/bin/python -m playwright install chromium
./.venv/bin/python -c "import cloakbrowser; cloakbrowser.ensure_binary()"
```

Always run with the venv interpreter:

```bash
./.venv/bin/python finder.py --dry-run
```

## Configure A Market

Create a private local override:

```bash
cp config.toml config.local.toml
```

Then set at least one source:

```toml
[sources.craigslist]
enabled = true
base_url = "https://YOUR-MARKET.craigslist.org/search"
sections = ["apa", "roo"]

[sources.zillow]
enabled = true
region_urls = [
  "https://www.zillow.com/YOUR-CITY-ST/rentals/",
]
```

List and test configured sources:

```bash
./.venv/bin/python finder.py --list-sources
./.venv/bin/python finder.py --test-source craigslist
```

To create a new parser:

```bash
./.venv/bin/python scripts/new_source.py my_source
```

See [docs/sources.md](docs/sources.md) for the source contract, scaffold flow,
and parser guidance.

Set location filters and Slack picker labels:

```toml
[search.region]
keywords = ["your city", "your neighborhood"]

[search.picker_locations.primary]
label = "Main search"
keywords = ["your city", "your neighborhood"]

[search.picker_locations.nearby]
label = "Nearby"
keywords = ["nearby city"]
```

For leasing-company pages, add public vacancy pages:

```toml
[sources.leasing]
enabled = true
pages = [
  { id = "example_manager", url = "https://example.com/vacancies", default_location = "Example City" },
]
```

For an authenticated portal, configure URLs and selectors, then log in once:

```toml
[sources.gated_portal]
enabled = true
login_url = "https://portal.example.com/login"
search_url = "https://portal.example.com/listings"
card_selector = ".listing-card"
default_location = "Example City"
```

```bash
./.venv/bin/python finder.py --login portal
```

## Run

```bash
./.venv/bin/python finder.py --dry-run        # print matches, record nothing
./.venv/bin/python finder.py --scrape-only    # refresh observed inventory only
./.venv/bin/python finder.py --best           # post the top fresh listing
./.venv/bin/python finder.py --digest         # post a digest and mark sent
./.venv/bin/python finder.py --email-daily
./.venv/bin/python finder.py --email-weekly
./.venv/bin/python finder.py --email-monthly
./.venv/bin/python slack_bot.py               # optional Slack picker
```

## Notifications

Put secrets in ignored `.env`:

```bash
SLACK_WEBHOOK_URL=<slack-webhook-url>
SLACK_BOT_TOKEN=<slack-bot-token>
SLACK_APP_TOKEN=<slack-app-token>
SLACK_PICKER_CHANNEL=housing-finder
SLACK_PICKER_CHANNEL_ID=

EMAIL_RECIPIENTS=<recipient-1>,<recipient-2>
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=<smtp-username>
SMTP_PASSWORD=<app-password>
SMTP_FROM=<from-address>
SMTP_USE_TLS=true
```

Use `slack-app-manifest.yaml` to create a minimal Slack app with incoming
webhooks and Socket Mode enabled. See [docs/slack.md](docs/slack.md) for the
step-by-step setup and test commands.

```bash
./.venv/bin/python scripts/check_slack.py          # no messages sent
./.venv/bin/python scripts/check_slack.py --api    # Slack API checks, no messages sent
./.venv/bin/python scripts/check_email.py          # no email sent
./.venv/bin/python scripts/check_email.py --smtp-login  # SMTP login only, no email sent
```

See [docs/email.md](docs/email.md) for SMTP setup.

## How It Works

`finder.py` loads config, runs each enabled source, applies `filters.py`, ranks
matches, records observed inventory in `store.sqlite`, and sends through
`notify.py`.

Sources live in `sources/` and expose:

```python
def fetch_listings(cfg: dict) -> list[Listing]:
    ...
```

Each source should return normalized `core.Listing` objects with a stable
per-source `id`, integer monthly `price` when known, bedroom count, URL,
location, and `housing_type` such as `apartment` or `roommates`.

Custom source modules are registered in config with `module = "sources.name"`;
you do not need to edit `finder.py`.

## Private Files

These are ignored and should not be committed:

- `.env`
- `config.local.toml`
- `.secrets/`
- `.venv/`
- `store.sqlite`
- `finder.log`
- `posts/`
- `reports/`
- `sources/private*/`, `sources/local*/`

If you maintain source modules for a specific private market or institution,
keep them under an ignored `sources/private/` or `sources/local/` path and load
them from a private branch or local patch.

## Deploy

The included user-level `systemd` units assume the project is checked out at
`~/housing-finder`. See [docs/server.md](docs/server.md).
