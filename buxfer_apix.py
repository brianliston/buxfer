"""Read-only client for Buxfer's private web API (/apix). See docs/private-api.md.

Undocumented and subject to change: everything here is isolated so a Buxfer
change only breaks the tools that use it.
"""
import httpx

import credentials

APIX_BASE = "https://www.buxfer.com/apix"
USER_AGENT = "buxfer-mcp (+https://github.com/spurkis/buxfer)"

SIGN_IN_MESSAGE = (
    "Not signed in to Buxfer's website (needed for rules and transaction details). "
    "Ask Claude to sign in with txSetSession."
)


class SessionError(Exception):
    """No website session, or it has expired."""


async def apix_get(path, params=None):
    cookie = credentials.get_session()
    if not cookie:
        raise SessionError(SIGN_IN_MESSAGE)
    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
            r = await client.get(
                f"{APIX_BASE}/{path}",
                params=params or {},
                headers={"cookie": cookie, "accept": "application/json", "user-agent": USER_AGENT},
            )
    except httpx.HTTPError as e:
        # Never echo the request: headers carry the session.
        raise ValueError(f"HTTP error ({type(e).__name__}) calling Buxfer /apix/{path}") from None

    if r.status_code in (301, 302, 303, 307, 308, 401, 403):
        raise SessionError("Buxfer website session has expired. " + SIGN_IN_MESSAGE)
    if "json" not in r.headers.get("content-type", ""):
        raise SessionError("Buxfer returned a web page instead of data; the session has probably expired. " + SIGN_IN_MESSAGE)
    try:
        data = r.json()
    except ValueError:
        raise ValueError(f"Buxfer /apix/{path} returned invalid JSON") from None
    err = data.get("error") if isinstance(data, dict) else None
    if r.status_code >= 400 or err:
        msg = err.get("message", "") if isinstance(err, dict) else str(err or "")
        if any(w in msg.lower() for w in ("access denied", "log in", "login", "session")):
            raise SessionError("Buxfer refused the website session. " + SIGN_IN_MESSAGE)
        raise ValueError(f"Buxfer /apix/{path} returned an error (HTTP {r.status_code}): {msg}".strip())
    return data


async def session_user():
    """Return the signed-in user's id, or raise SessionError."""
    data = await apix_get("session")
    if not data.get("id"):
        raise SessionError(SIGN_IN_MESSAGE)
    return data.get("id")


async def fetch_rules(max_pages=20):
    items, nav = [], 1
    for _ in range(max_pages):
        page = await apix_get("rules", {"navStart": nav})
        batch = page.get("items", [])
        if not batch:
            break
        items.extend(batch)
        nav += len(batch)
        try:
            if len(items) >= int(page.get("numTotalItems", 0)):
                break
        except (TypeError, ValueError):
            break
    return items


async def fetch_transaction(transaction_id):
    return await apix_get("transaction", {"id": transaction_id})
