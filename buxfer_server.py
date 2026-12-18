#!/usr/bin/env python3
"""
Simple Buxfer MCP Server - Manage your Buxfer transactions and accounts
"""
import json
import os
import sys
import asyncio
import logging
import json
import httpx
from mcp.server.fastmcp import FastMCP

import buxfer_apix
import credentials

# Configure logging to stderr
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    stream=sys.stderr
)
logger = logging.getLogger("buxfer-server")

# Initialize MCP server - NO PROMPT PARAMETER!
mcp = FastMCP("buxfer")

# Configuration
BUXFER_API_BASE = "https://www.buxfer.com/api"
BUXFER_TOKEN = credentials.get_token()  # OS keyring first, then BUXFER_TOKEN
LOGIN_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "buxfer_login.py")
LOGIN_TIMEOUT = 330  # seconds; the script itself gives up after 300

# === UTILITY FUNCTIONS ===

def fmt_amount(value):
    """Format a monetary value, tolerating string amounts from the API.

    No currency symbol: the API does not say which currency an account is in.
    """
    try:
        return f"{float(value):,.2f}"
    except (TypeError, ValueError):
        return str(value)

def signed_amount(txn):
    """Amount as Buxfer's UI shows it: the API sends expenses unsigned, the UI shows them negative."""
    amount = txn.get("amount", 0)
    if txn.get("type") == "expense":
        try:
            return -float(amount)
        except (TypeError, ValueError):
            pass
    return amount

def format_txn_account(txn):
    """Account name, or 'From --> To' for transfers (which have no accountName)."""
    source, target = txn.get("fromAccount"), txn.get("toAccount")
    if source or target:
        return f"{(source or {}).get('name', 'Unknown')} --> {(target or {}).get('name', 'Unknown')}"
    return txn.get("accountName", "Unknown")

def format_account(account):
    """Format a single account for display."""
    balance = account.get("balance", 0)
    last_synced = account.get("lastSynced", "Never")
    return f"• {account.get('name', 'Unknown')} ({account.get('bank', 'N/A')})\n  ID: {account.get('id', 'N/A')}\n  Balance: {fmt_amount(balance)}\n  Last Synced: {last_synced}"

def format_transaction(txn, detail=None):
    """Format a single transaction for display; detail is its private-API record, if fetched."""
    txn_type = txn.get("type", "unknown")
    status = txn.get("status", "")
    tags = txn.get("tags", "")
    account_name = format_txn_account(txn)
    
    result = f"• {txn.get('description', 'No description')} ({txn.get('date', 'No date')})\n"
    result += f"  ID: {txn.get('id', 'N/A')}\n"
    result += f"  Type: {txn_type} | Amount: {fmt_amount(signed_amount(txn))}\n"
    result += f"  Account: {account_name}"
    
    if status:
        result += f" | Status: {status}"
    if tags:
        result += f" | Tags: {tags}"
    
    extra_info = txn.get("extraInfo", "")
    if extra_info:
        result += f"\n  Info: {extra_info}"

    if detail:
        result += format_detail(detail)

    return result

def format_detail(detail):
    """Extra lines from the private API: memo, currency, split and attachment flags."""
    lines = ""
    if detail.get("memo"):
        lines += f"\n  Memo: {detail['memo']}"
    if detail.get("currency"):
        lines += f"\n  Currency: {detail['currency']}"
    flags = []
    if detail.get("isSplit"):
        flags.append("split")
    if detail.get("hasAttachment"):
        flags.append("has attachment")
    if flags:
        lines += f"\n  Flags: {', '.join(flags)}"
    return lines

MAX_DETAILS = 50  # private-API lookups per txTransactions call

async def fetch_details(transactions):
    """Fetch private-API details for up to MAX_DETAILS transactions.

    Returns (details_by_id, note). Never raises: without a website session the
    note explains how to sign in and the listing carries on without details.
    """
    ids = [t.get("id") for t in transactions[:MAX_DETAILS] if t.get("id")]
    if not ids:
        return {}, ""
    semaphore = asyncio.Semaphore(5)

    async def one(tid):
        async with semaphore:
            return tid, await buxfer_apix.fetch_transaction(tid)

    try:
        results = await asyncio.gather(*(one(t) for t in ids), return_exceptions=True)
    except Exception as e:  # pragma: no cover - gather with return_exceptions doesn't raise
        return {}, f"⚠️ Details unavailable: {e}"
    details, failed = {}, 0
    for r in results:
        if isinstance(r, buxfer_apix.SessionError):
            return {}, f"⚠️ {r}"
        if isinstance(r, Exception):
            failed += 1
            continue
        tid, data = r
        details[tid] = data
    note = ""
    if failed:
        note += f"⚠️ Details unavailable for {failed} transaction(s) (for example the parent of a split).\n"
    if len(transactions) > MAX_DETAILS:
        note += f"ℹ️ Details shown for the first {MAX_DETAILS} transactions only.\n"
    return details, note

async def make_buxfer_request(method, endpoint, params=None, data=None):
    """Make a request to the Buxfer API."""
    if not BUXFER_TOKEN:
        raise ValueError("No Buxfer API token: save one in the OS keyring (service 'buxfer-mcp', entry 'api-token') or set BUXFER_TOKEN")
    
    url = f"{BUXFER_API_BASE}/{endpoint}"
    
    # Add token to query params
    if params is None:
        params = {}
    params["token"] = BUXFER_TOKEN
    
    # httpx error messages include the request URL (which carries the token),
    # so never let them propagate verbatim.
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            if method.upper() == "GET":
                response = await client.get(url, params=params)
            elif method.upper() == "POST":
                response = await client.post(url, params=params, data=data)
            else:
                raise ValueError(f"Unsupported HTTP method: {method}")

            response.raise_for_status()
            result = response.json()
    except httpx.HTTPStatusError as e:
        raise ValueError(f"Buxfer API returned HTTP {e.response.status_code} for endpoint '{endpoint}'") from None
    except httpx.HTTPError as e:
        raise ValueError(f"HTTP error ({type(e).__name__}) calling Buxfer endpoint '{endpoint}'") from None

    # Check for API-level errors
    if "response" in result:
        status = result["response"].get("status", "")
        if status.startswith("ERROR"):
            raise ValueError(f"Buxfer API error: {status}")

    return result

# === MCP TOOLS ===

def format_saved_transaction(txn, heading, fallback_id="N/A"):
    """Format the transaction Buxfer echoes back after a create or change."""
    response_text = f"✅ {heading}\n\n"
    response_text += f"ID: {txn.get('id', fallback_id)}\n"
    response_text += f"Description: {txn.get('description', 'N/A')}\n"
    response_text += f"Amount: {fmt_amount(signed_amount(txn))}\n"
    response_text += f"Type: {txn.get('type', 'N/A')}\n"
    response_text += f"Date: {txn.get('date', 'N/A')}\n"
    response_text += f"Account: {format_txn_account(txn)}\n"
    response_text += f"Status: {txn.get('status', 'N/A')}"

    if txn.get('tags'):
        response_text += f"\nTags: {txn.get('tags')}"

    return response_text

@mcp.tool(name="txSetTransaction")
async def tx_set_transaction(transaction_id: str = "", description: str = "", amount: str = "", account_id: str = "", account_name: str = "", date: str = "", tags: str = "", transaction_type: str = "", status: str = "", from_account_id: str = "", to_account_id: str = "") -> str:
    """Create or change a Buxfer transaction; transaction_id decides. With transaction_id, only the fields you pass are changed (leave others empty to keep them; account_name is not accepted, use account_id). Without it, a new transaction is made: description, amount and account_id or account_name are required, transaction_type defaults to expense (expense/income/transfer/loan/etc) and status to cleared (cleared/pending). For a transfer between two accounts, pass both from_account_id and to_account_id instead of account_id/account_name; account_id/account_name alone also works, leaving the other side unset. Date is YYYY-MM-DD."""
    logger.info(f"Setting transaction: {transaction_id or description}")

    try:
        if (from_account_id or to_account_id) and (account_id or account_name):
            return "❌ Error: Use from_account_id/to_account_id for transfers, or account_id/account_name otherwise, not both"

        if transaction_id:
            if account_name:
                return "❌ Error: account_name only applies when creating; pass account_id to move a transaction"

            data = {"id": transaction_id}

            if description:
                data["description"] = description
            if amount:
                data["amount"] = amount
            if account_id:
                data["accountId"] = account_id
            if from_account_id:
                data["fromAccountId"] = from_account_id
            if to_account_id:
                data["toAccountId"] = to_account_id
            if date:
                data["date"] = date
            if tags:
                data["tags"] = tags
            if transaction_type:
                data["type"] = transaction_type
            if status:
                data["status"] = status

            if len(data) == 1:
                return "❌ Error: Provide at least one field to change"

            result = await make_buxfer_request("POST", "transaction_edit", data=data)
            if "response" in result:
                return format_saved_transaction(result["response"], "Transaction updated successfully!", transaction_id)
            return "❌ Error: Unexpected response format from Buxfer API"

        if not description:
            return "❌ Error: Description is required"
        if not amount:
            return "❌ Error: Amount is required"
        if from_account_id or to_account_id:
            if transaction_type != "transfer":
                return "❌ Error: from_account_id/to_account_id only apply to transfers; set transaction_type to transfer"
            if not from_account_id or not to_account_id:
                return "❌ Error: Provide both from_account_id and to_account_id, or just account_id for a one-sided transfer"
        elif not account_id and not account_name:
            return "❌ Error: Either account_id or account_name is required"

        data = {
            "description": description,
            "amount": amount,
            "type": transaction_type or "expense",
            "status": status or "cleared"
        }

        if account_id:
            data["accountId"] = account_id
        if account_name:
            data["accountName"] = account_name
        if from_account_id:
            data["fromAccountId"] = from_account_id
        if to_account_id:
            data["toAccountId"] = to_account_id
        if date:
            data["date"] = date
        if tags:
            data["tags"] = tags

        result = await make_buxfer_request("POST", "transaction_add", data=data)
        if "response" in result:
            return format_saved_transaction(result["response"], "Transaction added successfully!")
        return "❌ Error: Unexpected response format from Buxfer API"

    except Exception as e:
        logger.error(f"Error setting transaction: {e}")
        return f"❌ Error: {str(e)}"

@mcp.tool(name="txAccounts")
async def tx_accounts() -> str:
    """Get all Buxfer accounts with their current balances, IDs, banks, and last sync times."""
    logger.info("Fetching accounts list")
    
    try:
        result = await make_buxfer_request("GET", "accounts")
        
        if "response" in result and "accounts" in result["response"]:
            accounts = result["response"]["accounts"]
            
            if not accounts:
                return "ℹ️ No accounts found"
            
            response_text = f"📊 **Buxfer Accounts** ({len(accounts)} total)\n\n"
            
            for account in accounts:
                response_text += format_account(account) + "\n\n"
            
            # No grand total: accounts may be in different currencies
            return response_text.rstrip()
        
        return "❌ Error: Unexpected response format from Buxfer API"
        
    except Exception as e:
        logger.error(f"Error listing accounts: {e}")
        return f"❌ Error: {str(e)}"

MAX_AUTO_PAGES = 60  # safety cap when auto-paginating client-side filters (~6000 txns)
MAX_DISPLAY = 200    # cap on how many transactions to render in one response

RAW_DETAIL_SKIP = {"account", "fromAccount", "toAccount", "accessControl", "requireCaptcha", "__ts"}

def format_raw_transactions(transactions, num_total, truncated=False, details=None, details_note=""):
    """Render transactions exactly as Buxfer returned them, with every field.

    details maps transaction id to its private-API record; when given, it is added
    under a "details" key (minus account objects and page metadata)."""
    shown = transactions[:MAX_DISPLAY]
    if details:
        shown = [
            {**t, "details": {k: v for k, v in details[t.get("id")].items() if k not in RAW_DETAIL_SKIP}}
            if t.get("id") in details else t
            for t in shown
        ]
    out = {
        "numTransactions": num_total,
        "returned": len(shown),
        "matching": len(transactions),
        "scanTruncated": truncated,
    }
    if details_note:
        out["detailsNote"] = details_note.strip()
    out["transactions"] = shown
    return json.dumps(out, indent=2, ensure_ascii=False)

async def fetch_all_transactions(params):
    """Fetch all pages for the given server-side filters. Returns (transactions, num_total, truncated)."""
    first = await make_buxfer_request("GET", "transactions", params={**params, "page": 1})
    resp = first.get("response", {})
    transactions = list(resp.get("transactions", []))
    num_total = int(resp.get("numTransactions", 0))
    total_pages = (num_total + 99) // 100
    pages_to_fetch = min(total_pages, MAX_AUTO_PAGES)

    # Fetch remaining pages concurrently (bounded), preserving page order
    semaphore = asyncio.Semaphore(5)

    async def fetch_page(p):
        async with semaphore:
            r = await make_buxfer_request("GET", "transactions", params={**params, "page": p})
            return r.get("response", {}).get("transactions", [])

    pages = await asyncio.gather(*(fetch_page(p) for p in range(2, pages_to_fetch + 1)))
    for page_txns in pages:
        transactions.extend(page_txns)

    return transactions, num_total, total_pages > MAX_AUTO_PAGES

@mcp.tool(name="txTransactions")
async def tx_transactions(account_id: str = "", account_name: str = "", tag_name: str = "", start_date: str = "", end_date: str = "", month: str = "", status: str = "", transaction_type: str = "", untagged: bool = False, page: str = "1", raw: bool = False, details: bool = False) -> str:
    """Get transactions from Buxfer with optional filters: account_id, account_name, tag_name, start_date (YYYY-MM-DD), end_date (YYYY-MM-DD), month (e.g. 'jan 2024'), status (pending/cleared/reconciled), transaction_type (e.g. expense/income/transfer), untagged (true to show only transactions with no tags), page number for pagination. When transaction_type or untagged is set, all pages in the date range are fetched and filtered (scope with a date range for best results). Set raw to true to get the unmodified Buxfer JSON with every field. Set details to true to add each transaction's memo, currency, split and attachment flags (needs a Buxfer website session from txSetSession; first 50 transactions only); with raw, they are added under a "details" key."""
    logger.info("Fetching transactions")

    try:
        params = {}

        if account_id:
            params["accountId"] = account_id
        if account_name:
            params["accountName"] = account_name
        if tag_name:
            params["tagName"] = tag_name
        if start_date:
            params["startDate"] = start_date
        if end_date:
            params["endDate"] = end_date
        if month:
            params["month"] = month
        if status:
            params["status"] = status

        want_untagged = untagged
        client_filtering = bool(transaction_type) or want_untagged

        # Build the shared filter-description line
        filters_applied = []
        if account_name:
            filters_applied.append(f"Account: {account_name}")
        elif account_id:
            filters_applied.append(f"Account ID: {account_id}")
        if tag_name:
            filters_applied.append(f"Tag: {tag_name}")
        if start_date and end_date:
            filters_applied.append(f"Date: {start_date} to {end_date}")
        elif month:
            filters_applied.append(f"Month: {month}")
        if status:
            filters_applied.append(f"Status: {status}")
        if transaction_type:
            filters_applied.append(f"Type: {transaction_type}")
        if want_untagged:
            filters_applied.append("Untagged only")

        if client_filtering:
            transactions, num_total, truncated = await fetch_all_transactions(params)

            if transaction_type:
                transactions = [t for t in transactions if t.get("type", "").lower() == transaction_type.lower()]
            if want_untagged:
                transactions = [t for t in transactions if not t.get("tags")]

            if not transactions:
                return "ℹ️ No transactions found matching your criteria"

            if raw:
                detail_map, detail_note = await fetch_details(transactions[:MAX_DISPLAY]) if details else ({}, "")
                return format_raw_transactions(transactions, num_total, truncated, detail_map, detail_note)

            response_text = f"📋 **Buxfer Transactions** ({len(transactions)} matching, scanned {num_total} total)\n\n"
            if filters_applied:
                response_text += f"**Filters:** {', '.join(filters_applied)}\n\n"
            if truncated:
                response_text += f"⚠️ Only the most recent {MAX_AUTO_PAGES * 100} transactions were scanned — narrow the date range for a complete view.\n\n"

            shown = transactions[:MAX_DISPLAY]
            detail_map, detail_note = await fetch_details(shown) if details else ({}, "")
            if detail_note:
                response_text += detail_note + "\n"
            for txn in shown:
                response_text += format_transaction(txn, detail_map.get(txn.get("id"))) + "\n\n"
            if len(transactions) > MAX_DISPLAY:
                response_text += f"…and {len(transactions) - MAX_DISPLAY} more (showing first {MAX_DISPLAY}).\n\n"

            # No total: accounts may be in different currencies
            return response_text.rstrip()

        # Default: single-page behavior
        if page:
            params["page"] = page

        result = await make_buxfer_request("GET", "transactions", params=params)

        if "response" in result and "transactions" in result["response"]:
            transactions = result["response"]["transactions"]
            num_total = int(result["response"].get("numTransactions", 0))

            if not transactions:
                return "ℹ️ No transactions found matching your criteria"

            if raw:
                detail_map, detail_note = await fetch_details(transactions) if details else ({}, "")
                return format_raw_transactions(transactions, num_total, details=detail_map, details_note=detail_note)

            current_page = int(page) if page else 1
            response_text = f"📋 **Buxfer Transactions** (Page {current_page}, {len(transactions)} of {num_total} total)\n\n"

            if filters_applied:
                response_text += f"**Filters:** {', '.join(filters_applied)}\n\n"

            detail_map, detail_note = await fetch_details(transactions) if details else ({}, "")
            if detail_note:
                response_text += detail_note + "\n"
            for txn in transactions:
                response_text += format_transaction(txn, detail_map.get(txn.get("id"))) + "\n\n"

            # Add pagination info
            if num_total > len(transactions):
                total_pages = (num_total + 99) // 100  # Round up
                response_text += f"**Page {current_page} of {total_pages}** (Use page parameter to view more)"

            return response_text

        return "❌ Error: Unexpected response format from Buxfer API"

    except Exception as e:
        logger.error(f"Error listing transactions: {e}")
        return f"❌ Error: {str(e)}"

@mcp.tool(name="txBudgets")
async def tx_budgets() -> str:
    """Get all Buxfer budgets with their limits, remaining amounts, periods, and associated tags."""
    logger.info("Fetching budgets list")

    try:
        result = await make_buxfer_request("GET", "budgets")

        if "response" in result and "budgets" in result["response"]:
            budgets = result["response"]["budgets"]

            if not budgets:
                return "ℹ️ No budgets found"

            response_text = f"📊 **Buxfer Budgets** ({len(budgets)} total)\n\n"

            for budget in budgets:
                limit = budget.get("limit", "N/A")
                remaining = budget.get("remaining", 0)
                response_text += f"• {budget.get('name', 'Unknown')}\n"
                response_text += f"  ID: {budget.get('id', 'N/A')}\n"
                response_text += f"  Limit: {limit} | Remaining: {fmt_amount(remaining)}\n"
                response_text += f"  Period: {budget.get('period', 'N/A')}"
                if budget.get("currentPeriod"):
                    response_text += f" ({budget.get('currentPeriod')})"
                if budget.get("tags"):
                    response_text += f"\n  Tags: {budget.get('tags')}"
                response_text += "\n\n"

            return response_text

        return "❌ Error: Unexpected response format from Buxfer API"

    except Exception as e:
        logger.error(f"Error listing budgets: {e}")
        return f"❌ Error: {str(e)}"

@mcp.tool(name="txTags")
async def tx_tags() -> str:
    """Get all Buxfer transaction tags with their IDs and parent tag relationships."""
    logger.info("Fetching tags list")

    try:
        result = await make_buxfer_request("GET", "tags")

        if "response" in result and "tags" in result["response"]:
            tags = result["response"]["tags"]

            if not tags:
                return "ℹ️ No tags found"

            response_text = f"🏷️ **Buxfer Tags** ({len(tags)} total)\n\n"

            for tag in tags:
                response_text += f"• {tag.get('name', 'Unknown')}\n"
                response_text += f"  ID: {tag.get('id', 'N/A')}"
                parent_id = tag.get("parentId", -1)
                if parent_id and parent_id != -1:
                    response_text += f" | Parent ID: {parent_id}"
                response_text += "\n\n"

            return response_text

        return "❌ Error: Unexpected response format from Buxfer API"

    except Exception as e:
        logger.error(f"Error listing tags: {e}")
        return f"❌ Error: {str(e)}"

# === WEBSITE SESSION (private API) ===

def format_rule(rule):
    """Format one rule from /apix/rules: its filters (all must match) and actions."""
    data = rule.get("data", {}) or {}
    filters = []
    for f in data.get("filters", []) or []:
        value = f.get("valueForDisplay", f.get("value", ""))
        filters.append(f"{f.get('filter', '?')} {f.get('matchType', '?')} \"{value}\"")
    actions = []
    for a in data.get("actions", []) or []:
        value = a.get("valueForDisplay")
        if value is None:
            raw = a.get("value")
            if isinstance(raw, list):
                value = ", ".join(str(v.get("name", v)) if isinstance(v, dict) else str(v) for v in raw)
            elif isinstance(raw, dict):
                value = raw.get("name", raw.get("id", ""))
            else:
                value = raw
        actions.append(f"{a.get('action', '?')} \"{value}\"")
    text = f"• Rule {rule.get('id', 'N/A')}\n"
    text += f"  If: {' AND '.join(filters) if filters else '(no filters)'}\n"
    text += f"  Then: {'; '.join(actions) if actions else '(no actions)'}"
    return text

@mcp.tool(name="txRules")
async def tx_rules(search: str = "") -> str:
    """Get Buxfer's auto-categorisation rules: each rule's filters (description, account, amount, type, date; all must match) and actions (add tags, set description, type or status). search keeps rules whose filters or actions contain the text, case-insensitive (e.g. a supplier name or a tag). Read-only; needs a Buxfer website session from txSetSession."""
    logger.info("Fetching rules")
    try:
        rules = await buxfer_apix.fetch_rules()
    except buxfer_apix.SessionError as e:
        return f"🔒 {e}"
    except Exception as e:
        logger.error(f"Error listing rules: {e}")
        return f"❌ Error: {str(e)}"

    total = len(rules)
    if search:
        needle = search.lower()
        rules = [r for r in rules if needle in json.dumps(r.get("data", {}), ensure_ascii=False).lower()]
    if not rules:
        return f"ℹ️ No rules found{' matching ' + repr(search) if search else ''} ({total} rules in total)"

    heading = f"⚙️ **Buxfer Rules** ({len(rules)} of {total}" + (f" matching '{search}'" if search else "") + ")\n\n"
    return heading + "\n\n".join(format_rule(r) for r in rules)

async def run_login_script():
    """Run buxfer_login.py in its own process; returns (ok, message)."""
    proc = await asyncio.create_subprocess_exec(
        sys.executable, LOGIN_SCRIPT,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=LOGIN_TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        return False, "The sign-in window didn't finish in time."
    lines = [l for l in out.decode(errors="replace").splitlines() if l.strip()]
    try:
        status = json.loads(lines[-1])
        return bool(status.get("ok")), str(status.get("message", ""))
    except (IndexError, ValueError):
        return False, f"The sign-in helper stopped unexpectedly (exit code {proc.returncode})."

@mcp.tool(name="txSetSession")
async def tx_set_session(clear: bool = False) -> str:
    """Sign in to Buxfer's website so the rules and transaction-detail tools work. Opens a browser window on the person's computer at Buxfer's login page; the person signs in there themselves (Claude never sees the password), and the session is saved in the OS keyring. Takes up to 5 minutes while waiting for the person. With clear=true, removes the saved session instead. Also checks the API token used by the other tools and reports whether it works."""
    if clear:
        credentials.clear_session()
        return "✅ Buxfer website session removed from the keyring."

    session_text = None
    if credentials.get_session():
        try:
            await buxfer_apix.session_user()
            session_text = "✅ Already signed in to Buxfer's website."
        except buxfer_apix.SessionError:
            pass  # expired: sign in again
        except Exception as e:
            logger.warning(f"Session check failed: {e}")

    if session_text is None:
        logger.info("Opening Buxfer sign-in window")
        ok, message = await run_login_script()
        session_text = ("✅ " if ok else "❌ ") + message

    return session_text + "\n" + await token_status()

TOKEN_HELP = "see the README, 'Save your API token'"

async def token_status():
    """One line on the API token used by the other tools: present, where from, and valid."""
    source = credentials.token_source()
    if not BUXFER_TOKEN or not source:
        return f"⚠️ No Buxfer API token, so the other Buxfer tools won't work ({TOKEN_HELP})."
    try:
        await make_buxfer_request("GET", "tags")
    except Exception:
        return f"⚠️ The Buxfer API token was refused or couldn't be checked ({TOKEN_HELP})."
    if source == "keyring":
        return "✅ API token OK (from the OS keyring)."
    return f"✅ API token OK, but it's in the Claude config as plain text ({TOKEN_HELP})."

# === SERVER STARTUP ===
if __name__ == "__main__":
    logger.info("Starting Buxfer MCP server...")
    
    if credentials.migrate_token_from_env():
        BUXFER_TOKEN = credentials.get_token()
    if not BUXFER_TOKEN:
        logger.warning("No Buxfer API token - the public-API tools will report an error")
    if not credentials.get_session():
        logger.info("No Buxfer website session - txRules and transaction details need txSetSession")
    
    try:
        mcp.run(transport='stdio')
    except Exception as e:
        logger.error(f"Server error: {e}", exc_info=True)
        sys.exit(1)
