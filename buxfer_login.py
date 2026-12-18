#!/usr/bin/env python3
"""Open a browser window for the person to sign in to buxfer.com, then save the
website session in the OS keyring.

Run by the txSetSession tool as a separate process; can also be run by hand:
    python buxfer_login.py

The person types into Buxfer's own page. This script never reads the password;
it reads only the cookies Buxfer sets after sign-in, and writes them to the
keyring (never to stdout or a file). The last line of stdout is a JSON status.
"""
import json
import sys
import time

import credentials
import default_browser

LOGIN_URL = "https://www.buxfer.com/login"
SESSION_URL = "https://www.buxfer.com/apix/session"
TIMEOUT_SECONDS = 300


def result(ok, message):
    print(json.dumps({"ok": ok, "message": message}), flush=True)
    return 0 if ok else 1


def signed_in(context):
    try:
        r = context.request.get(SESSION_URL, headers={"accept": "application/json"})
        if not r.ok:
            return False
        data = r.json()
        return bool(isinstance(data, dict) and data.get("id") and not data.get("error"))
    except Exception:
        return False


def cookie_header(context):
    cookies = context.cookies(["https://www.buxfer.com"])
    return "; ".join(f"{c['name']}={c['value']}" for c in cookies)


def first_line(e):
    lines = str(e).strip().splitlines()
    return f"{type(e).__name__}: {lines[0][:200]}" if lines else type(e).__name__


def launch(p):
    """Open a browser Playwright can drive, always with a fresh, temporary profile:
    Playwright's own Chromium if installed, else the default browser if it is
    Chromium-based (Brave, Chrome, Edge, ...), else Chrome, else Edge.

    Playwright's Chromium comes first because it has no auto-updater: an installed
    browser launched from Python may try to update itself, which macOS's App
    Management protection blocks with a "python3 was prevented from modifying"
    notice. Returns (browser, name, skipped); raises with each reason if none opens."""
    attempts = [("Playwright Chromium", {})]
    default_exe = default_browser.chromium_default_browser()
    if default_exe:
        attempts.append((f"default browser ({default_exe})", {"executable_path": default_exe}))
    attempts += [("Chrome", {"channel": "chrome"}), ("Edge", {"channel": "msedge"})]
    errors = [] if default_exe else ["default browser: not Chromium-based or not found"]
    for name, options in attempts:
        try:
            return p.chromium.launch(headless=False, **options), name, errors
        except Exception as e:
            errors.append(f"{name}: {first_line(e)}")
    raise RuntimeError(" | ".join(errors))


def main():
    if not credentials.keyring_available():
        return result(False, "No OS keyring is available, so the session can't be stored safely. "
                             "Install the 'keyring' package or set BUXFER_SESSION_COOKIE yourself.")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return result(False, "Playwright isn't installed. In the server's Python environment run: "
                             "pip install playwright")

    with sync_playwright() as p:
        try:
            browser, browser_name, skipped = launch(p)
        except Exception as e:
            return result(False, f"Couldn't open a browser ({e}). Use a Chromium-based browser "
                                 "(Brave, Chrome, Edge) or run: .venv/bin/playwright install chromium")
        context = browser.new_context()  # fresh, temporary profile
        page = context.new_page()
        page.goto(LOGIN_URL)

        deadline = time.time() + TIMEOUT_SECONDS
        try:
            while time.time() < deadline:
                if "/login" not in page.url and signed_in(context):
                    if not credentials.set_session(cookie_header(context)):
                        return result(False, "Signed in, but the session couldn't be saved to the keyring.")
                    note = f" Used {browser_name}" + (f" (skipped: {'; '.join(skipped)})" if skipped else "") + "."
                    return result(True, "Signed in to Buxfer's website; session saved to the OS keyring." + note)
                page.wait_for_timeout(1000)
            return result(False, f"No sign-in after {TIMEOUT_SECONDS // 60} minutes; the window was closed.")
        except Exception:
            if page.is_closed() or not browser.is_connected():
                return result(False, "The sign-in window was closed before signing in.")
            return result(False, "The sign-in window stopped unexpectedly.")
        finally:
            try:
                browser.close()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
