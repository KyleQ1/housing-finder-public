# Adding Sources

A source is a Python module with one function:

```python
def fetch_listings(cfg: dict) -> list[Listing]:
    ...
```

It returns normalized `core.Listing` objects. Filtering, ranking, dedupe, Slack,
and email are handled elsewhere.

## Fast Path

Scaffold a source:

```bash
./.venv/bin/python scripts/new_source.py my_source
```

Add the printed config to ignored `config.local.toml`, then test just that
source:

```bash
./.venv/bin/python finder.py --test-source my_source
```

Enable it for normal runs once the parser returns sane listings:

```bash
./.venv/bin/python finder.py --dry-run
```

## Config Registration

Custom sources do not require editing `finder.py`. Register them in config:

```toml
[sources.my_source]
enabled = true
module = "sources.my_source"
interval_hours = 24
url = "https://example.com/rentals"
default_location = "Example City"
```

`module` can point at any importable module. Keep private or location-specific
modules under ignored `sources/private/` or `sources/local/`.

## Listing Rules

Each returned listing should have:

- `source`: stable source key, usually `cfg["_source_name"]`.
- `id`: stable per-source ID. Dedupe uses `source:id`.
- `title`: human-readable listing title.
- `price`: integer monthly rent in dollars, or `None`.
- `bedrooms`: integer bedroom count, `0` for studio, or `None`.
- `location`: city/neighborhood/free text.
- `url`: canonical detail URL.
- `housing_type`: `apartment` for whole units, `roommates` for rooms/shares.
- `lease_term`: `year`, `month_to_month`, `summer`, `short_term`, or `unknown`.

Use helpers from `core.py` where possible:

```python
from core import fetch, parse_price, parse_bedrooms, infer_lease_term
```

## Parser Shape

Prefer structured data when the page exposes it:

- JSON-LD scripts
- embedded app state JSON
- public API responses
- predictable server-rendered listing cards

Use browser automation only when the source requires JavaScript or a saved
login session. Browser sources should import `browser` inside the source path so
stdlib-only sources stay lightweight.

## Debugging

List configured sources:

```bash
./.venv/bin/python finder.py --list-sources
```

Fetch one source:

```bash
./.venv/bin/python finder.py --test-source my_source
```

Run the full filter pipeline without recording or posting:

```bash
./.venv/bin/python finder.py --dry-run -v
```
