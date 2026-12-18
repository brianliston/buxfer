"""Tests for the sign-in helper's browser choice."""
import os
import plistlib
import sys
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import buxfer_login
import default_browser


# === default browser detection ===

def _mac_home(tmp_path, bundle):
    prefs = tmp_path / "Library/Preferences/com.apple.LaunchServices"
    prefs.mkdir(parents=True)
    handlers = [{"LSHandlerContentType": "public.html", "LSHandlerRoleAll": "com.apple.safari"},
                {"LSHandlerURLScheme": "https", "LSHandlerRoleAll": bundle}]
    (prefs / "com.apple.launchservices.secure.plist").write_bytes(plistlib.dumps({"LSHandlers": handlers}))
    app = tmp_path / "Brave Browser.app"
    (app / "Contents/MacOS").mkdir(parents=True)
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "Brave Browser"}))
    (app / "Contents/MacOS/Brave Browser").write_text("")
    return str(app)


def test_mac_brave_default(tmp_path, monkeypatch):
    app = _mac_home(tmp_path, "com.brave.Browser")
    monkeypatch.setenv("HOME", str(tmp_path))
    with patch.object(default_browser.sys, "platform", "darwin"), \
         patch.object(default_browser, "_run", return_value=app + "\n"):
        assert default_browser.chromium_default_browser() == os.path.join(app, "Contents/MacOS/Brave Browser")


def test_mac_safari_default_is_skipped(tmp_path, monkeypatch):
    _mac_home(tmp_path, "com.apple.Safari")
    monkeypatch.setenv("HOME", str(tmp_path))
    run = MagicMock()
    with patch.object(default_browser.sys, "platform", "darwin"), patch.object(default_browser, "_run", run):
        assert default_browser.chromium_default_browser() is None
    run.assert_not_called()


def test_linux_firefox_default_is_skipped():
    with patch.object(default_browser.sys, "platform", "linux"), \
         patch.object(default_browser, "_run", return_value="firefox.desktop\n"):
        assert default_browser.chromium_default_browser() is None


def test_detection_never_raises():
    with patch.object(default_browser.sys, "platform", "darwin"), \
         patch.object(default_browser, "_mac_default_bundle", side_effect=RuntimeError("x")):
        assert default_browser.chromium_default_browser() is None


# === launch order ===

def _playwright(fail_names):
    p = MagicMock()

    def launch(headless, **options):
        key = options.get("executable_path") or options.get("channel") or "bundled"
        if key in fail_names:
            raise RuntimeError(f"{key} missing\nmore detail")
        return key
    p.chromium.launch.side_effect = launch
    return p


def test_launch_prefers_playwright_chromium():
    with patch.object(default_browser, "chromium_default_browser", return_value="/Apps/Brave"):
        browser, name, skipped = buxfer_login.launch(_playwright(set()))
    assert (browser, name, skipped) == ("bundled", "Playwright Chromium", [])


def test_launch_uses_default_browser_without_playwright_chromium():
    with patch.object(default_browser, "chromium_default_browser", return_value="/Apps/Brave"):
        browser, name, skipped = buxfer_login.launch(_playwright({"bundled"}))
    assert (browser, name) == ("/Apps/Brave", "default browser (/Apps/Brave)")
    assert skipped[0].startswith("Playwright Chromium: RuntimeError: bundled missing")


def test_launch_falls_back_in_order():
    with patch.object(default_browser, "chromium_default_browser", return_value=None):
        browser, name, skipped = buxfer_login.launch(_playwright({"bundled", "chrome"}))
    assert (browser, name) == ("msedge", "Edge")
    assert skipped[0] == "default browser: not Chromium-based or not found"


def test_launch_reports_every_reason():
    with patch.object(default_browser, "chromium_default_browser", return_value="/Apps/Brave"):
        with pytest.raises(RuntimeError) as ei:
            buxfer_login.launch(_playwright({"/Apps/Brave", "chrome", "msedge", "bundled"}))
    msg = str(ei.value)
    assert "default browser (/Apps/Brave): RuntimeError: /Apps/Brave missing" in msg
    assert "Playwright Chromium" in msg and "more detail" not in msg


def test_mac_finds_app_when_spotlight_misses(tmp_path, monkeypatch):
    """Spotlight's search is case-sensitive by default; fall back to the Applications folder."""
    home = tmp_path / "home"
    home.mkdir()
    prefs = home / "Library/Preferences/com.apple.LaunchServices"
    prefs.mkdir(parents=True)
    (prefs / "com.apple.launchservices.secure.plist").write_bytes(plistlib.dumps(
        {"LSHandlers": [{"LSHandlerURLScheme": "https", "LSHandlerRoleAll": "com.brave.browser"}]}))
    app = home / "Applications/Brave Browser.app"
    (app / "Contents/MacOS").mkdir(parents=True)
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps(
        {"CFBundleExecutable": "Brave Browser", "CFBundleIdentifier": "com.brave.Browser"}))
    (app / "Contents/MacOS/Brave Browser").write_text("")
    monkeypatch.setenv("HOME", str(home))
    with patch.object(default_browser.sys, "platform", "darwin"), \
         patch.object(default_browser, "_run", return_value=""):
        assert default_browser.chromium_default_browser() == str(app / "Contents/MacOS/Brave Browser")
