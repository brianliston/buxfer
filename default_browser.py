"""Find the person's default browser, if it is one Playwright can drive (Chromium-based).

Best effort and never raises: returns an executable path, or None. Safari and
Firefox can't be driven this way, so they return None.
"""
import os
import plistlib
import re
import shlex
import subprocess
import sys

# Chromium-based browsers by macOS bundle id, Windows ProgId prefix, or Linux .desktop name.
CHROMIUM_MAC_BUNDLES = {
    "com.google.chrome", "com.google.chrome.beta", "com.google.chrome.canary",
    "com.brave.browser", "com.brave.browser.beta", "com.brave.browser.nightly",
    "com.microsoft.edgemac", "com.vivaldi.vivaldi", "com.operasoftware.opera",
    "company.thebrowser.browser", "org.chromium.chromium",
}
CHROMIUM_WIN_PROGIDS = ("chromehtml", "bravehtml", "msedgehtm", "vivaldihtm", "operastable")
CHROMIUM_LINUX_NAMES = ("chrome", "chromium", "brave", "microsoft-edge", "vivaldi", "opera")


def _run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return ""


def _mac_default_bundle():
    path = os.path.expanduser(
        "~/Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist")
    try:
        with open(path, "rb") as f:
            handlers = plistlib.load(f).get("LSHandlers", [])
    except Exception:
        return None
    for h in handlers:
        if h.get("LSHandlerURLScheme") in ("https", "http"):
            bundle = h.get("LSHandlerRoleAll") or h.get("LSHandlerRoleViewer")
            if bundle:
                return bundle.lower()
    return None


def _mac_app_executable(app, bundle_id=None):
    """The app's main executable, if its Info.plist matches bundle_id (case-insensitive)."""
    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
            info = plistlib.load(f)
    except Exception:
        return None
    if bundle_id and str(info.get("CFBundleIdentifier", "")).lower() != bundle_id:
        return None
    exe = info.get("CFBundleExecutable")
    candidate = os.path.join(app, "Contents", "MacOS", exe or "")
    return candidate if exe and os.path.isfile(candidate) else None


def _mac_executable(bundle_id):
    """Find the app for a (lower-case) bundle id: Spotlight first, then the Applications folders.

    LaunchServices stores bundle ids in lower case, but apps declare them in mixed
    case (com.brave.Browser), so every comparison here ignores case."""
    for app in _run(["mdfind", f"kMDItemCFBundleIdentifier == '{bundle_id}'c"]).splitlines():
        exe = _mac_app_executable(app)
        if exe:
            return exe
    for folder in ("/Applications", os.path.expanduser("~/Applications")):
        try:
            names = os.listdir(folder)
        except Exception:
            continue
        for name in names:
            if name.endswith(".app"):
                exe = _mac_app_executable(os.path.join(folder, name), bundle_id)
                if exe:
                    return exe
    return None


def _windows_default():
    try:
        import winreg
        key = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            prog_id = winreg.QueryValueEx(k, "ProgId")[0]
        if not prog_id.lower().startswith(CHROMIUM_WIN_PROGIDS):
            return None
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog_id + r"\shell\open\command") as k:
            command = winreg.QueryValueEx(k, "")[0]
        exe = re.match(r'\s*"([^"]+)"|\s*(\S+)', command)
        path = exe and (exe.group(1) or exe.group(2))
        return path if path and os.path.isfile(path) else None
    except Exception:
        return None


def _linux_default():
    desktop = _run(["xdg-settings", "get", "default-web-browser"]).strip()
    if not desktop or not any(n in desktop.lower() for n in CHROMIUM_LINUX_NAMES):
        return None
    dirs = [os.path.expanduser("~/.local/share/applications"), "/usr/share/applications",
            "/usr/local/share/applications", "/var/lib/flatpak/exports/share/applications"]
    for d in dirs:
        try:
            with open(os.path.join(d, desktop)) as f:
                for line in f:
                    if line.startswith("Exec="):
                        exe = shlex.split(line[5:])[0]
                        if os.path.isabs(exe) and os.path.isfile(exe):
                            return exe
                        return _run(["which", exe]).strip() or None
        except Exception:
            continue
    return None


def chromium_default_browser():
    """Executable path of the default browser if it is Chromium-based, else None."""
    try:
        if sys.platform == "darwin":
            bundle = _mac_default_bundle()
            return _mac_executable(bundle) if bundle in CHROMIUM_MAC_BUNDLES else None
        if sys.platform.startswith("win"):
            return _windows_default()
        return _linux_default()
    except Exception:
        return None
