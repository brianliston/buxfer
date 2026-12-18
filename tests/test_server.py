"""Tests for buxfer_server. Run with: python -m pytest tests/ -v"""
import asyncio
import json
import os
import sys
from unittest.mock import AsyncMock, patch

import httpx
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("BUXFER_TOKEN", "test-token")

import buxfer_server
import credentials


def run(coro):
    return asyncio.run(coro)


# === fmt_amount ===

def test_fmt_amount_float():
    assert buxfer_server.fmt_amount(1234.5) == "1,234.50"


def test_fmt_amount_string():
    assert buxfer_server.fmt_amount("1234.5") == "1,234.50"


def test_fmt_amount_garbage():
    assert buxfer_server.fmt_amount("N/A") == "N/A"
    assert buxfer_server.fmt_amount(None) == "None"


# === token never leaks via HTTP errors ===

def _mock_client_raising(exc):
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.get.side_effect = exc
    client.post.side_effect = exc
    return client


def test_http_status_error_scrubs_token():
    token = "secret-token-value"
    url = f"https://www.buxfer.com/api/accounts?token={token}"
    request = httpx.Request("GET", url)
    response = httpx.Response(401, request=request)
    exc = httpx.HTTPStatusError("Client error '401' for url " + url, request=request, response=response)

    with patch.object(credentials, "get_token", return_value=token), \
         patch("httpx.AsyncClient", return_value=_mock_client_raising(exc)):
        with pytest.raises(ValueError) as ei:
            run(buxfer_server.make_buxfer_request("GET", "accounts"))
    assert token not in str(ei.value)
    assert "401" in str(ei.value)


def test_connect_error_scrubs_token():
    token = "secret-token-value"
    exc = httpx.ConnectError(f"failed to connect https://www.buxfer.com/api/accounts?token={token}")

    with patch.object(credentials, "get_token", return_value=token), \
         patch("httpx.AsyncClient", return_value=_mock_client_raising(exc)):
        with pytest.raises(ValueError) as ei:
            run(buxfer_server.make_buxfer_request("GET", "accounts"))
    assert token not in str(ei.value)


def test_missing_token_raises():
    with patch.object(credentials, "get_token", return_value=""):
        with pytest.raises(ValueError):
            run(buxfer_server.make_buxfer_request("GET", "accounts"))


# === txSetTransaction: create (no transaction_id) ===

def test_set_transaction_create_requires_fields():
    assert "Description is required" in run(buxfer_server.tx_set_transaction())
    assert "Amount is required" in run(buxfer_server.tx_set_transaction(description="x"))
    assert "account_id or account_name" in run(
        buxfer_server.tx_set_transaction(description="x", amount="5")
    )


def test_set_transaction_create_string_amount_response():
    """API echoing amount back as a string must not turn success into an error."""
    mock_result = {"response": {"id": 1, "description": "Coffee", "amount": "4.50",
                                "type": "expense", "date": "2026-06-10",
                                "accountName": "Cash", "status": "cleared"}}
    with patch.object(buxfer_server, "make_buxfer_request", AsyncMock(return_value=mock_result)):
        out = run(buxfer_server.tx_set_transaction(description="Coffee", amount="4.50", account_name="Cash"))
    assert "✅" in out
    assert "Amount: -4.50" in out


def test_set_transaction_create_api_error():
    with patch.object(buxfer_server, "make_buxfer_request",
                      AsyncMock(side_effect=ValueError("Buxfer API error: ERROR"))):
        out = run(buxfer_server.tx_set_transaction(description="x", amount="5", account_name="Cash"))
    assert "❌" in out


# === txSetTransaction: change (transaction_id) ===

def test_set_transaction_change_requires_a_field():
    assert "at least one field" in run(buxfer_server.tx_set_transaction(transaction_id="123"))
    assert "account_name only applies when creating" in run(
        buxfer_server.tx_set_transaction(transaction_id="123", account_name="Cash")
    )


def test_set_transaction_key_decides_endpoint():
    """transaction_id present -> transaction_edit (patch); absent -> transaction_add."""
    req = AsyncMock(return_value={"response": {"id": 7}})
    with patch.object(buxfer_server, "make_buxfer_request", req):
        run(buxfer_server.tx_set_transaction(transaction_id="7", tags="food"))
        assert req.call_args.args[1] == "transaction_edit"
        assert req.call_args.kwargs["data"] == {"id": "7", "tags": "food"}

        run(buxfer_server.tx_set_transaction(description="x", amount="5", account_name="Cash"))
        assert req.call_args.args[1] == "transaction_add"
        assert req.call_args.kwargs["data"]["type"] == "expense"


# === tool names (admin's docs/connector-tool-names.md) ===

def test_tool_names_follow_connector_standard():
    names = {t.name for t in run(buxfer_server.mcp.list_tools())}
    assert names == {"txSetTransaction", "txAccounts", "txTransactions", "txBudgets", "txTags", "txRules", "txSetSession"}


# === txAccounts ===

def test_tx_accounts_string_balance():
    mock_result = {"response": {"accounts": [
        {"id": 1, "name": "Checking", "bank": "Bank", "balance": "100.25"},
        {"id": 2, "name": "Savings", "bank": "Bank", "balance": 50},
    ]}}
    with patch.object(buxfer_server, "make_buxfer_request", AsyncMock(return_value=mock_result)):
        out = run(buxfer_server.tx_accounts())
    assert "Balance: 100.25" in out
    assert "$" not in out
    assert "Total" not in out  # balances may be in different currencies


# === txTransactions ===

def test_tx_transactions_single_page():
    mock_result = {"response": {"numTransactions": 1, "transactions": [
        {"id": 1, "description": "Coffee", "amount": 4.5, "type": "expense",
         "date": "2026-06-10", "accountName": "Cash"},
    ]}}
    with patch.object(buxfer_server, "make_buxfer_request", AsyncMock(return_value=mock_result)):
        out = run(buxfer_server.tx_transactions())
    assert "Coffee" in out
    assert "Amount: -4.50" in out


def test_tx_transactions_untagged_filter():
    mock_result = {"response": {"numTransactions": 2, "transactions": [
        {"id": 1, "description": "Tagged", "amount": 1, "type": "expense", "tags": "food"},
        {"id": 2, "description": "Untagged", "amount": 2, "type": "expense", "tags": ""},
    ]}}
    with patch.object(buxfer_server, "make_buxfer_request", AsyncMock(return_value=mock_result)):
        out = run(buxfer_server.tx_transactions(untagged=True))
    assert "Untagged" in out
    assert "Tagged\n" not in out  # only the untagged txn rendered


def test_tx_transactions_type_filter_paginates():
    """Client-side type filtering fetches all pages."""
    call_count = {"n": 0}

    async def fake_request(method, endpoint, params=None, data=None):
        call_count["n"] += 1
        page = params.get("page", 1)
        return {"response": {"numTransactions": 150, "transactions": [
            {"id": page, "description": f"Page{page}", "amount": 1, "type": "expense"},
        ]}}

    with patch.object(buxfer_server, "make_buxfer_request", fake_request):
        out = run(buxfer_server.tx_transactions(transaction_type="expense"))
    assert call_count["n"] == 2  # 150 txns -> 2 pages
    assert "Page1" in out and "Page2" in out


def test_tx_transactions_raw_keeps_every_field():
    """raw=True passes through fields the text formatter does not know about."""
    txn = {"id": 1, "description": "Test transfer", "amount": 100.0, "type": "transfer",
           "someUnknownField": {"id": 9, "name": "Elsewhere"}}
    mock_result = {"response": {"numTransactions": 1, "transactions": [txn]}}
    with patch.object(buxfer_server, "make_buxfer_request", AsyncMock(return_value=mock_result)):
        single = json.loads(run(buxfer_server.tx_transactions(raw=True)))
        filtered = json.loads(run(buxfer_server.tx_transactions(transaction_type="transfer", raw=True)))
    assert single["transactions"] == [txn]
    assert filtered["transactions"] == [txn]


# === transfers ===

TRANSFER = {"id": 5, "description": "Test transfer", "amount": 100.0, "type": "transfer",
            "fromAccount": {"id": 1, "name": "Checking"}, "toAccount": {"id": 2, "name": "Savings"}}


def test_transfer_shows_both_accounts():
    out = buxfer_server.format_transaction(TRANSFER)
    assert "Account: Checking --> Savings" in out
    assert "Amount: 100.00" in out


def test_set_transaction_create_transfer():
    req = AsyncMock(return_value={"response": TRANSFER})
    with patch.object(buxfer_server, "make_buxfer_request", req):
        out = run(buxfer_server.tx_set_transaction(
            description="x", amount="5", transaction_type="transfer",
            from_account_id="1", to_account_id="2"))
        data = req.call_args.kwargs["data"]
        assert (data["fromAccountId"], data["toAccountId"]) == ("1", "2")
        assert "accountId" not in data
        assert "Checking --> Savings" in out


def test_set_transaction_create_transfer_with_only_account_id():
    req = AsyncMock(return_value={"response": {"id": 6, "type": "transfer"}})
    with patch.object(buxfer_server, "make_buxfer_request", req):
        out = run(buxfer_server.tx_set_transaction(
            description="x", amount="5", transaction_type="transfer", account_id="1"))
    data = req.call_args.kwargs["data"]
    assert "✅" in out
    assert (data["type"], data["accountId"]) == ("transfer", "1")
    assert "fromAccountId" not in data and "toAccountId" not in data


def test_set_transaction_rejects_bad_transfer_accounts():
    req = AsyncMock()
    base = {"description": "x", "amount": "5"}
    with patch.object(buxfer_server, "make_buxfer_request", req):
        for extra in (
            {"transaction_type": "transfer", "from_account_id": "1"},
            {"from_account_id": "1", "to_account_id": "2"},
            {"transaction_id": "7", "account_id": "1", "to_account_id": "2"},
        ):
            assert "❌" in run(buxfer_server.tx_set_transaction(**base, **extra))
    req.assert_not_called()
