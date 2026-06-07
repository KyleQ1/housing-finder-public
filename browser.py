"""Playwright helpers for sources that need a real browser or a login.

Kept separate from the core so the stdlib-only sources (Craigslist) never import
Playwright. Saved login sessions live in .secrets/ as storage_state JSON — that's
cookies + localStorage, NOT your password. We never store credentials; you log
in interactively once and we reuse the session until it expires.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

SECRETS_DIR = Path(__file__).with_name(".secrets")


def state_path(source: str) -> Path:
    return SECRETS_DIR / f"{source}_state.json"


def interactive_login(source: str, start_url: str) -> None:
    """Open a visible browser, let the user log in by hand,
    then save the session to .secrets/<source>_state.json."""
    from playwright.sync_api import sync_playwright

    SECRETS_DIR.mkdir(exist_ok=True)
    SECRETS_DIR.chmod(0o700)
    dest = state_path(source)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        ctx = browser.new_context()
        page = ctx.new_page()
        page.goto(start_url, wait_until="domcontentloaded")
        print("\n" + "=" * 64)
        print(f"  A browser window opened for: {source}")
        print("  1. Log in fully, until you can see your listings.")
        print("  2. Then come back here and press Enter to save the session.")
        print("=" * 64)
        input("\nPress Enter once you're logged in... ")
        ctx.storage_state(path=str(dest))
        browser.close()
    dest.chmod(0o600)
    print(f"\nSaved session to {dest} (cookies only, no password).")


@contextmanager
def authed_page(source: str, *, headless: bool = True, stealth: bool = False):
    """Yield a headless page using a previously saved login session.

    stealth=True uses CloakBrowser's patched Chromium instead of stock
    Playwright (for anti-bot sites). Never use stealth for credentialed sources.
    """
    sp = state_path(source)
    storage = str(sp) if sp.exists() else None

    if stealth:
        # CloakBrowser manages its own Playwright; launch() takes headless
        # directly (not the Playwright object) and returns a Browser.
        import cloakbrowser
        browser = cloakbrowser.launch(headless=headless)
        ctx = browser.new_context(storage_state=storage)
        page = ctx.new_page()
        try:
            yield page
        finally:
            browser.close()
    else:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=headless)
            ctx = browser.new_context(storage_state=storage)
            page = ctx.new_page()
            try:
                yield page
            finally:
                browser.close()


def has_session(source: str) -> bool:
    return state_path(source).exists()
