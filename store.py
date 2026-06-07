"""SQLite-backed memory of listings we've already alerted on, so each place is
sent to Slack exactly once."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from core import Listing
from preferences import DEFAULT_PREFS

DB_PATH = Path(__file__).with_name("store.sqlite")


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH)
    c.execute(
        """CREATE TABLE IF NOT EXISTS seen (
               key        TEXT PRIMARY KEY,
               source     TEXT,
               price      INTEGER,
               url        TEXT,
               first_seen TEXT DEFAULT (datetime('now'))
           )"""
    )
    c.execute(
        """CREATE TABLE IF NOT EXISTS source_runs (
               source   TEXT PRIMARY KEY,
               last_run REAL          -- epoch seconds
           )"""
    )
    c.execute(
        """CREATE TABLE IF NOT EXISTS listings (
               key             TEXT PRIMARY KEY,
               source          TEXT,
               listing_id      TEXT,
               title           TEXT,
               price           INTEGER,
               bedrooms        INTEGER,
               housing_type    TEXT,
               lease_term      TEXT,
               availability    TEXT,
               location        TEXT,
               url             TEXT,
               first_seen      TEXT DEFAULT (datetime('now')),
               last_seen       TEXT DEFAULT (datetime('now')),
               last_matched    TEXT,
               seen_count      INTEGER DEFAULT 1,
               match_count     INTEGER DEFAULT 0
           )"""
    )
    c.execute(
        """CREATE TABLE IF NOT EXISTS slack_user_prefs (
               user_id            TEXT PRIMARY KEY,
               lease              TEXT,
               housing_groups     TEXT,
               budget_per_bedroom INTEGER,
               locations          TEXT,
               updated_at         TEXT DEFAULT (datetime('now'))
           )"""
    )
    existing = {
        row[1] for row in c.execute("PRAGMA table_info(listings)").fetchall()
    }
    for column, definition in {
        "lease_term": "TEXT",
        "availability": "TEXT",
    }.items():
        if column not in existing:
            c.execute(f"ALTER TABLE listings ADD COLUMN {column} {definition}")
    return c


def get_slack_user_prefs(user_id: str) -> dict:
    with _conn() as c:
        row = c.execute(
            """SELECT lease, housing_groups, budget_per_bedroom, locations
               FROM slack_user_prefs
               WHERE user_id = ?""",
            (user_id,),
        ).fetchone()
    if not row:
        return dict(DEFAULT_PREFS)
    return {
        "lease": row[0],
        "housing_groups": (row[1] or "").split(","),
        "budget_per_bedroom": row[2],
        "locations": (row[3] or "").split(","),
    }


def save_slack_user_prefs(user_id: str, prefs: dict) -> dict:
    clean = dict(DEFAULT_PREFS)
    clean.update(prefs)
    with _conn() as c:
        c.execute(
            """INSERT INTO slack_user_prefs (
                   user_id, lease, housing_groups, budget_per_bedroom, locations
               )
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET
                   lease = excluded.lease,
                   housing_groups = excluded.housing_groups,
                   budget_per_bedroom = excluded.budget_per_bedroom,
                   locations = excluded.locations,
                   updated_at = datetime('now')""",
            (
                user_id,
                clean["lease"],
                ",".join(clean["housing_groups"]),
                clean["budget_per_bedroom"],
                ",".join(clean["locations"]),
            ),
        )
    return clean


def peek_new(listings: list[Listing]) -> list[Listing]:
    """Return only listings not seen before, WITHOUT recording them.

    Separating peek from mark lets the caller cap how many it actually sends and
    only mark those — so anything held back is still 'new' on the next run
    instead of being silently swallowed.
    """
    with _conn() as c:
        return [
            lst for lst in listings
            if not c.execute(
                "SELECT 1 FROM seen WHERE key = ?", (lst.key,)
            ).fetchone()
        ]


def is_due(source: str, interval_hours: float, now: float) -> bool:
    """True if `source` hasn't run within the last `interval_hours`."""
    with _conn() as c:
        row = c.execute(
            "SELECT last_run FROM source_runs WHERE source = ?", (source,)
        ).fetchone()
    if not row or row[0] is None:
        return True
    return (now - row[0]) >= interval_hours * 3600


def record_run(source: str, now: float) -> None:
    with _conn() as c:
        c.execute(
            "INSERT INTO source_runs (source, last_run) VALUES (?, ?) "
            "ON CONFLICT(source) DO UPDATE SET last_run = excluded.last_run",
            (source, now),
        )


def mark_seen(listings: list[Listing]) -> None:
    """Record listings as seen so they won't alert again."""
    with _conn() as c:
        for lst in listings:
            c.execute(
                "INSERT OR IGNORE INTO seen (key, source, price, url) "
                "VALUES (?, ?, ?, ?)",
                (lst.key, lst.source, lst.price, lst.url),
            )


def record_listings(listings: list[Listing], matched_keys: set[str]) -> None:
    """Record the latest inventory so we can inspect observed listings later."""
    with _conn() as c:
        for lst in listings:
            is_match = lst.key in matched_keys
            c.execute(
                """INSERT INTO listings (
                       key, source, listing_id, title, price, bedrooms,
                       housing_type, lease_term, availability, location, url,
                       last_matched, match_count
                   )
                   VALUES (
                       ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                       CASE WHEN ? THEN datetime('now') ELSE NULL END,
                       ?
                   )
                   ON CONFLICT(key) DO UPDATE SET
                       title = excluded.title,
                       price = excluded.price,
                       bedrooms = excluded.bedrooms,
                       housing_type = excluded.housing_type,
                       lease_term = excluded.lease_term,
                       availability = excluded.availability,
                       location = excluded.location,
                       url = excluded.url,
                       last_seen = datetime('now'),
                       last_matched = CASE
                           WHEN ? THEN datetime('now')
                           ELSE listings.last_matched
                       END,
                       seen_count = listings.seen_count + 1,
                       match_count = listings.match_count + ?
                """,
                (
                    lst.key,
                    lst.source,
                    lst.id,
                    lst.title,
                    lst.price,
                    lst.bedrooms,
                    lst.housing_type,
                    lst.lease_term,
                    lst.availability,
                    lst.location,
                    lst.url,
                    1 if is_match else 0,
                    1 if is_match else 0,
                    1 if is_match else 0,
                    1 if is_match else 0,
                ),
            )


def recent_matched_listings(days: int) -> list[Listing]:
    """Return listings that matched search criteria within the last N days."""
    with _conn() as c:
        rows = c.execute(
            """SELECT
                   source, listing_id, title, price, bedrooms, housing_type,
                   lease_term, availability, location, url
               FROM listings
               WHERE last_matched IS NOT NULL
                 AND last_matched >= datetime('now', ?)
                 AND NOT (source = 'icon' AND listing_id LIKE 'floorplan:%')
               ORDER BY last_matched DESC""",
            (f"-{int(days)} days",),
        ).fetchall()
    return [
        Listing(
            source=row[0],
            id=row[1],
            title=row[2],
            price=row[3],
            bedrooms=row[4],
            housing_type=row[5] or "",
            lease_term=row[6] or "",
            availability=row[7] or "",
            location=row[8] or "",
            url=row[9] or "",
        )
        for row in rows
    ]


def recent_observed_listings(days: int) -> list[Listing]:
    """Return listings observed by any source within the last N days."""
    with _conn() as c:
        rows = c.execute(
            """SELECT
                   source, listing_id, title, price, bedrooms, housing_type,
                   lease_term, availability, location, url
               FROM listings
               WHERE last_seen >= datetime('now', ?)
                 AND NOT (source = 'icon' AND listing_id LIKE 'floorplan:%')
               ORDER BY last_seen DESC""",
            (f"-{int(days)} days",),
        ).fetchall()
    return [
        Listing(
            source=row[0],
            id=row[1],
            title=row[2],
            price=row[3],
            bedrooms=row[4],
            housing_type=row[5] or "",
            lease_term=row[6] or "",
            availability=row[7] or "",
            location=row[8] or "",
            url=row[9] or "",
        )
        for row in rows
    ]
