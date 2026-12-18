"""Buxfer credentials: OS keyring first, environment variables as a fallback.

Two independent credentials:
- API token (public API), keyring entry "api-token", env BUXFER_TOKEN
- website session cookie header (private API), keyring entry "web-session",
  env BUXFER_SESSION_COOKIE

The password is never stored or read here.
"""
import logging
import os

logger = logging.getLogger("buxfer-server")
_warned = set()  # plain-text warnings already logged (credentials are read on every call)


def _env_get(name):
    value = os.environ.get(name, "")
    if value and name not in _warned:
        _warned.add(name)
        logger.warning(f"Using {name} from the environment (stored in plain text)")
    return value

SERVICE = "buxfer-mcp"
TOKEN_ENTRY = "api-token"
SESSION_ENTRY = "web-session"
TOKEN_ENV = "BUXFER_TOKEN"
SESSION_ENV = "BUXFER_SESSION_COOKIE"

try:  # keyring is optional: without it we behave exactly as before (env only)
    import keyring
    from keyring.errors import KeyringError
except ImportError:  # pragma: no cover - depends on install
    keyring = None

    class KeyringError(Exception):
        pass


def _keyring_get(entry):
    if keyring is None:
        return ""
    try:
        return keyring.get_password(SERVICE, entry) or ""
    except Exception as e:  # no backend, locked keychain, etc.
        logger.warning(f"Keyring unavailable ({type(e).__name__}); using environment variables")
        return ""


def _keyring_set(entry, value):
    if keyring is None:
        return False
    try:
        keyring.set_password(SERVICE, entry, value)
        return True
    except Exception as e:
        logger.warning(f"Could not save to keyring ({type(e).__name__})")
        return False


def _keyring_delete(entry):
    if keyring is None:
        return False
    try:
        keyring.delete_password(SERVICE, entry)
        return True
    except Exception:
        return False


def keyring_available():
    if keyring is None:
        return False
    try:
        backend = keyring.get_keyring()
        # The "fail" backend means no usable OS keyring.
        return "fail" not in type(backend).__module__
    except Exception:
        return False


def get_token():
    token = _keyring_get(TOKEN_ENTRY)
    if token:
        return token
    return _env_get(TOKEN_ENV)


def token_source():
    """Where the API token comes from: "keyring", "config" (environment) or ""."""
    if _keyring_get(TOKEN_ENTRY):
        return "keyring"
    return "config" if os.environ.get(TOKEN_ENV) else ""


def get_session():
    cookie = _keyring_get(SESSION_ENTRY)
    if cookie:
        return cookie
    return _env_get(SESSION_ENV)


def set_session(cookie_header):
    return _keyring_set(SESSION_ENTRY, cookie_header)


def clear_session():
    return _keyring_delete(SESSION_ENTRY)


def migrate_token_from_env():
    """Copy BUXFER_TOKEN into the keyring once. Returns True if it was copied."""
    env_token = os.environ.get(TOKEN_ENV, "")
    if not env_token or not keyring_available():
        return False
    if _keyring_get(TOKEN_ENTRY):
        return False
    if _keyring_set(TOKEN_ENTRY, env_token):
        logger.info(f"Copied {TOKEN_ENV} into the OS keyring; you can now remove it from the Claude config")
        return True
    return False
