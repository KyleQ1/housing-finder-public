#!/usr/bin/env python3
"""Scaffold a new source module from sources/example_source.py."""
from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "sources" / "example_source.py"


def _source_name(raw: str) -> str:
    name = re.sub(r"[^a-z0-9_]+", "_", raw.strip().lower()).strip("_")
    if not name or not re.match(r"^[a-z_]", name):
        raise SystemExit("source name must start with a letter or underscore")
    return name


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("name", help="source key, such as my_property_manager")
    parser.add_argument("--force", action="store_true", help="overwrite an existing file")
    args = parser.parse_args()

    name = _source_name(args.name)
    dest = ROOT / "sources" / f"{name}.py"
    if dest.exists() and not args.force:
        raise SystemExit(f"{dest} already exists; use --force to overwrite")
    text = TEMPLATE.read_text(encoding="utf-8").replace("example_source", name)
    dest.write_text(text, encoding="utf-8")

    print(f"Created {dest.relative_to(ROOT)}")
    print()
    print("Add this to config.local.toml:")
    print()
    print(f"[sources.{name}]")
    print("enabled = true")
    print(f'module = "sources.{name}"')
    print('url = "https://example.com/rentals"')
    print('default_location = "Example City"')
    print()
    print(f"Then run: ./.venv/bin/python finder.py --test-source {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
