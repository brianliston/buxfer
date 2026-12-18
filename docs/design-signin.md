# Design: website sign-in, keyring credentials, rules and memos

Status: proposed, 2026-12-17.

## Goal

Let Claude read Buxfer data that the public API doesn't expose (rules, memo, currency, split flags) without storing a password anywhere, and without plain-text secrets in the Claude config file. How the private API works is in [private-api.md](private-api.md).

## Credentials

There are two independent credentials:

| | API token | Website session |
|---|---|---|
| Used by | today's tools (public API) | `txRules`, transaction details (private API) |
| Obtained by | `POST /api/login` with email and password | signing in on buxfer.com |
| Stored in | OS keyring, else `BUXFER_TOKEN` | OS keyring, else `BUXFER_SESSION_COOKIE` |

- **Keyring:** Python's `keyring` library (macOS Keychain, Windows Credential Manager, Linux Secret Service). Service name `buxfer-mcp`, entries `api-token` and `web-session`.
- **Lookup order:** keyring first, then the environment variable. Using an environment variable logs a warning that it is stored in plain text.
- **Token migration:** on start, if `BUXFER_TOKEN` is set and the keyring has no token, the server copies it into the keyring and logs that the config line can be removed. Nothing is written back to the config.
- **The password is never stored or read by this server.** The sign-in window lets the person type into Buxfer's own page; the server reads only the resulting cookies.

## Sign-in (`txSetSession`)

A write tool by the connector naming standard: it creates or replaces the website session.

1. The tool starts `buxfer_login.py` as a separate process (so the MCP stdio stream is never touched).
2. That script uses Playwright to open a visible browser window (Playwright's Chromium if installed, since it has no auto-updater for macOS App Management to block; then the default browser if Chromium-based, found by `default_browser.py`; then Chrome; then Edge) on `https://www.buxfer.com/login`, in a fresh, temporary profile.
3. The person signs in, including any captcha or MFA.
4. The script polls `GET /apix/session` with the window's cookies until it returns a user id (up to 5 minutes), then saves the `buxfer.com` cookies as one `Cookie` header in the keyring and closes the window.
5. The tool reports success, or the reason it stopped (closed window, timeout, Playwright missing).

`clear=true` removes the stored session (sign out locally).

## Graceful degradation

- **No token, session present:** public-API tools return "No Buxfer API token…"; private-API tools work.
- **Token, no session:** today's tools behave exactly as before. `txRules` and `txTransactions(details=true)` return "Not signed in to Buxfer's website. Ask Claude to sign in (txSetSession)." `txTransactions` without `details` is unchanged.
- **Expired session:** the private API returns an error or HTML; the client raises `SessionExpired` and the tools give the same sign-in message.
- **No `keyring` or no OS keyring backend:** environment variables only, as today.
- **No `playwright`:** `txSetSession` explains how to install it; everything else works.

## New read tools

- `txRules(search="")`: all rules (`GET /apix/rules`), each with its filters and actions. `search` keeps rules whose filters or actions contain the text (case-insensitive), e.g. a supplier name or a tag.
- `txTransactions(..., details=false)`: with `details=true`, each listed transaction is enriched from `GET /apix/transaction?id=` with memo, currency (when not the default), split flag and attachment flag. Capped at 50 lookups per call, 5 at a time.

## Not in this change

- Any private-API **write** (memo, split). Needs its requests captured first and the owner's go-ahead.
- Reading split parents: `GET /apix/transaction?id=` returns an error for the parent of a split; the web app uses an HTML fragment. Pieces are returned as normal transactions.

## Open questions

1. **New users' API token.** The sign-in window can't produce one (Buxfer only issues tokens for a password, and the window doesn't read the password). Options: keep the README's one-off token step, or later move the existing tools to the private API so the session is the only credential.
2. **Session lifetime** is unknown; observe how often sign-in is needed.
3. **Dependency weight:** `playwright` adds about 40 MB. It is only imported by the sign-in script.
