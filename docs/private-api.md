# Buxfer private web API (`/apix`)

Observed 2026-12-17 from Buxfer's own web app while signed in, using GET requests only. Buxfer doesn't document this API and can change it without notice. Treat everything here as "seen working", not as a contract.

## Two APIs

| | Public API | Private web API |
|---|---|---|
| Base | `https://www.buxfer.com/api/<command>` | `https://www.buxfer.com/apix/<resource>` |
| Docs | [buxfer.com/help/api](https://www.buxfer.com/help/api) | none |
| Auth | `token` query parameter from `POST /api/login` | browser session cookie from `POST /apix/session` |
| Used by | the MCP server today | Buxfer's web app; [buxfer-ts-client](https://github.com/nisan-tagar/buxfer-ts-client) `src/apix/` |
| Memo, currency, splits, attachments, rules | no | yes |

## Sign-in

- `POST /apix/session` with a JSON body `{"email": ..., "password": ...}`. A wrong password still returns HTTP 200, with `{"error": {...}}` in the body.
- On success the server sets a session cookie. It is **HttpOnly**, so page JavaScript can't read it; only the browser sends it. The other cookies you can see (`AWSALB*`) only pin the load balancer.
- `GET /apix/session` returns the signed-in user (`id`, `email`, `preferences`, `membership`, ...). Use it as the "am I signed in?" check.
- Every response carries `requireCaptcha`, and the session carries `requireMfa`. So a scripted password sign-in can be blocked by a captcha or MFA at any time.
- Sign-in with Google, Facebook or Apple (`/login/thirdparty?source=...`) gives the same session cookie, with no Buxfer password involved.

## Endpoints seen

All return JSON. Lists return `{items, numTotalItems, navStart, listSize, ...}`.

| Path | Returns | Notes |
|---|---|---|
| `GET /apix/session` | current user | see above |
| `GET /apix/transactions?navStart=1` | transaction list | each item adds `memo`, `currency`, `isSplit`, `canSplit`, `amounts {total, spent}`, `amountType`, `hasAttachment`, `fromAccount` (full account object) to the public fields. Paging and filter parameters (`navStart`, `listSize`, `accountId`) didn't behave as in the public API in a quick test; the web app's own list query still needs capturing. |
| `GET /apix/transaction?id=<id>` | one transaction | same fields as a list item, plus `account` and `sharers`. `/apix/transaction/<id>` returns HTTP 400. |
| `GET /apix/rules?navStart=1` | all rules (several hundred came back in one page) | each `{id, data: {filters[], actions[]}}`. Filter: `{filter, matchType, value, valueForDisplay}`, e.g. `description`/`phrase`, `account`/`equal` (value is the account id). Action: `{action, value, valueForDisplay}`, e.g. `tag_add` with a list of `{id, name, relativeName, parentId}` tags. |
| `GET /apix/accounts?navStart=1` | accounts | adds `type`, `typeName`, `sectionName`, `bank`, `currency` (via ts-client), `balanceInDefaultCurrency`. |

Web pages such as `/a/transactions` and `/transaction/details` return HTML fragments for the old UI, not JSON. Ignore them.

## What this means for the fields we want

- **Memo:** `memo` on each transaction (free text). Useful for links to receipts. The web app shows a URL line under the memo, but in the example seen it was the same link, so it looks like the memo's link displayed as a link rather than a separate field (not confirmed).
- **URL / attachment:** `hasAttachment` is a boolean only. Attachment endpoints aren't captured yet.
- **Currency:** `currency` on each transaction (null means the account's default) and on each account.
- **Splits** (checked on one bill split across two tags): each piece is its own transaction with its own id, amount and tag, and `canEdit`/`canSplit` false. The public API already returns the pieces, but not the parent. The parent (the bank line, which holds the memo) returned an error from `/apix/transaction?id=`; the web app reads it from the old HTML fragment `/transaction/details?id=<id>&__mode=async`. How pieces link to their parent is not yet known.
- **Rules:** fully readable, as above.
- **Writes** (edit memo, split): not explored. They need capturing from the web app's edit form, before any write tool is designed.

## Options for the MCP server without storing a password

1. **Browser-side reads (no secrets).** A skill runs the GET calls above inside a browser where the owner is already signed in, and saves the results (for example a rules export). The MCP server stays on the public API.
2. **Session cookie in the OS keyring (chosen).** The owner signs in on Buxfer's own page, and only the resulting session cookie is saved to the OS keyring, where the server reads it. Nothing goes in the Claude config file. It stops working when the session expires (lifetime unknown); `GET /apix/session` tells the server when to ask for a fresh one. See [design-signin.md](design-signin.md).
3. **Password in a keyring or config:** rejected; the server never handles the password.
