"""Tests for the keyring credentials, the private-API client and the tools that use them."""
import asyncio
import json
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("BUXFER_TOKEN", "test-token")

import buxfer_apix
import buxfer_server
import credentials


def run(coro):
    return asyncio.run(coro)


class FakeKeyring:
    def __init__(self, store=None):
        self.store = dict(store or {})

    def get_password(self, service, entry):
        return self.store.get((service, entry))

    def set_password(self, service, entry, value):
        self.store[(service, entry)] = value

    def delete_password(self, service, entry):
        self.store.pop((service, entry), None)

    def get_keyring(self):
        return self  # module name isn't a "fail" backend


# === credentials ===

def test_keyring_wins_over_env(monkeypatch):
    kr = FakeKeyring({("buxfer-mcp", "api-token"): "from-keyring"})
    monkeypatch.setenv("BUXFER_TOKEN", "from-env")
    with patch.object(credentials, "keyring", kr):
        assert credentials.get_token() == "from-keyring"


def test_env_fallback_without_keyring(monkeypatch):
    monkeypatch.setenv("BUXFER_TOKEN", "from-env")
    monkeypatch.delenv("BUXFER_SESSION_COOKIE", raising=False)
    with patch.object(credentials, "keyring", None):
        assert credentials.get_token() == "from-env"
        assert credentials.get_session() == ""


def test_broken_keyring_falls_back_to_env(monkeypatch):
    kr = MagicMock()
    kr.get_password.side_effect = RuntimeError("locked")
    monkeypatch.setenv("BUXFER_TOKEN", "from-env")
    with patch.object(credentials, "keyring", kr):
        assert credentials.get_token() == "from-env"


def test_token_migrates_once(monkeypatch):
    kr = FakeKeyring()
    monkeypatch.setenv("BUXFER_TOKEN", "from-env")
    with patch.object(credentials, "keyring", kr):
        assert credentials.migrate_token_from_env() is True
        assert kr.store[("buxfer-mcp", "api-token")] == "from-env"
        assert credentials.migrate_token_from_env() is False  # already there


def test_session_set_and_clear():
    kr = FakeKeyring()
    with patch.object(credentials, "keyring", kr):
        assert credentials.set_session("a=1; b=2")
        assert credentials.get_session() == "a=1; b=2"
        credentials.clear_session()
        assert kr.store == {}


# === private-API client ===

def _client_returning(response):
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.get.return_value = response
    return client


def _resp(status, body, content_type="application/json; charset=utf-8"):
    text = body if isinstance(body, str) else json.dumps(body)
    return httpx.Response(status, text=text, headers={"content-type": content_type},
                          request=httpx.Request("GET", "https://www.buxfer.com/apix/x"))


def test_apix_without_session_raises_session_error():
    with patch.object(credentials, "get_session", return_value=""):
        with pytest.raises(buxfer_apix.SessionError):
            run(buxfer_apix.apix_get("rules"))


@pytest.mark.parametrize("response", [
    _resp(401, {"error": {"message": "x"}}),
    _resp(302, "", "text/html"),
    _resp(200, "<html>login</html>", "text/html"),
    _resp(400, {"error": {"type": "client", "message": "Access denied"}}),
])
def test_apix_expired_session(response):
    with patch.object(credentials, "get_session", return_value="sid=secret-cookie"), \
         patch("httpx.AsyncClient", return_value=_client_returning(response)):
        with pytest.raises(buxfer_apix.SessionError) as ei:
            run(buxfer_apix.apix_get("rules"))
    assert "secret-cookie" not in str(ei.value)


def test_apix_other_error_is_not_a_session_error():
    response = _resp(200, {"error": {"message": "Sorry, an error was encountered.", "name": "SystemError"}})
    with patch.object(credentials, "get_session", return_value="sid=x"), \
         patch("httpx.AsyncClient", return_value=_client_returning(response)):
        with pytest.raises(ValueError):
            run(buxfer_apix.apix_get("transaction", {"id": 1}))


def test_apix_network_error_hides_cookie():
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.get.side_effect = httpx.ConnectError("boom sid=secret-cookie")
    with patch.object(credentials, "get_session", return_value="sid=secret-cookie"), \
         patch("httpx.AsyncClient", return_value=client):
        with pytest.raises(ValueError) as ei:
            run(buxfer_apix.apix_get("rules"))
    assert "secret-cookie" not in str(ei.value)


def test_fetch_rules_pages_until_total():
    pages = [
        {"items": [{"id": 1}, {"id": 2}], "numTotalItems": 3},
        {"items": [{"id": 3}], "numTotalItems": 3},
    ]
    with patch.object(buxfer_apix, "apix_get", AsyncMock(side_effect=pages)) as get:
        rules = run(buxfer_apix.fetch_rules())
    assert [r["id"] for r in rules] == [1, 2, 3]
    assert get.call_args_list[1].args[1] == {"navStart": 3}


# === txRules ===

RULES = [
    {"id": 10, "data": {
        "filters": [{"filter": "description", "matchType": "phrase", "value": "City Hydro", "valueForDisplay": "City Hydro"},
                    {"filter": "account", "matchType": "equal", "value": 5, "valueForDisplay": "Home Checking"}],
        "actions": [{"action": "tag_add", "value": [{"id": 1, "name": "Home / Utilities / Electricity"}],
                     "valueForDisplay": "Home / Utilities / Electricity"}]}},
    {"id": 11, "data": {
        "filters": [{"filter": "description", "matchType": "phrase", "value": "Gas Co"}],
        "actions": [{"action": "tag_add", "value": [{"id": 2, "name": "Cottage / Utilities / Gas"}]}]}},
]


def test_tx_rules_formats_and_searches():
    with patch.object(buxfer_apix, "fetch_rules", AsyncMock(return_value=RULES)):
        out = run(buxfer_server.tx_rules(search="hydro"))
    assert "1 of 2" in out
    assert 'description phrase "City Hydro" AND account equal "Home Checking"' in out
    assert 'tag_add "Home / Utilities / Electricity"' in out
    assert "Gas Co" not in out


def test_tx_rules_action_without_display_value():
    with patch.object(buxfer_apix, "fetch_rules", AsyncMock(return_value=RULES)):
        out = run(buxfer_server.tx_rules(search="gas co"))
    assert 'tag_add "Cottage / Utilities / Gas"' in out


def test_tx_rules_without_session_says_how_to_sign_in():
    with patch.object(credentials, "get_session", return_value=""):
        out = run(buxfer_server.tx_rules())
    assert "txSetSession" in out


# === token but no session: today's tools unchanged, details degrade ===

LISTING = {"response": {"numTransactions": 1, "transactions": [
    {"id": 7, "description": "City Hydro MSP", "date": "2026-11-05", "type": "expense",
     "amount": 113, "accountName": "Home Checking", "tags": "Home / Utilities / Electricity"}]}}


def test_transactions_work_without_session():
    with patch.object(credentials, "get_session", return_value=""), \
         patch.object(buxfer_server, "make_buxfer_request", AsyncMock(return_value=LISTING)):
        out = run(buxfer_server.tx_transactions())
    assert "City Hydro MSP" in out
    assert "txSetSession" not in out


def test_transaction_details_without_session_still_list():
    with patch.object(credentials, "get_session", return_value=""), \
         patch.object(buxfer_server, "make_buxfer_request", AsyncMock(return_value=LISTING)):
        out = run(buxfer_server.tx_transactions(details=True))
    assert "City Hydro MSP" in out
    assert "txSetSession" in out


def test_transaction_details_show_memo_and_flags():
    detail = {"id": 7, "memo": "https://drive.google.com/file/d/abc/view", "currency": None,
              "isSplit": True, "hasAttachment": False}
    with patch.object(buxfer_server, "make_buxfer_request", AsyncMock(return_value=LISTING)), \
         patch.object(buxfer_apix, "fetch_transaction", AsyncMock(return_value=detail)):
        out = run(buxfer_server.tx_transactions(details=True))
    assert "Memo: https://drive.google.com/file/d/abc/view" in out
    assert "Flags: split" in out
    assert "Currency" not in out


def test_transaction_details_partial_failure():
    with patch.object(buxfer_server, "make_buxfer_request", AsyncMock(return_value=LISTING)), \
         patch.object(buxfer_apix, "fetch_transaction", AsyncMock(side_effect=ValueError("SystemError"))):
        out = run(buxfer_server.tx_transactions(details=True))
    assert "City Hydro MSP" in out
    assert "Details unavailable for 1" in out


# === txSetSession ===

def test_set_session_clear():
    kr = FakeKeyring({("buxfer-mcp", "web-session"): "a=1"})
    with patch.object(credentials, "keyring", kr):
        out = run(buxfer_server.tx_set_session(clear=True))
    assert "removed" in out
    assert kr.store == {}


def test_set_session_already_signed_in_skips_window():
    login = AsyncMock()
    with patch.object(credentials, "get_session", return_value="a=1"), \
         patch.object(buxfer_apix, "session_user", AsyncMock(return_value=123)), \
         patch.object(buxfer_server, "run_login_script", login), \
         patch.object(buxfer_server, "token_status", AsyncMock(return_value="token ok")):
        out = run(buxfer_server.tx_set_session())
    assert "Already signed in" in out
    login.assert_not_called()


def test_set_session_expired_opens_window():
    with patch.object(credentials, "get_session", return_value="a=1"), \
         patch.object(buxfer_apix, "session_user", AsyncMock(side_effect=buxfer_apix.SessionError("x"))), \
         patch.object(buxfer_server, "run_login_script", AsyncMock(return_value=(True, "Signed in"))), \
         patch.object(buxfer_server, "token_status", AsyncMock(return_value="token ok")):
        out = run(buxfer_server.tx_set_session())
    assert out.startswith("✅ Signed in\n")


def test_run_login_script_parses_last_line(tmp_path):
    script = tmp_path / "fake_login.py"
    script.write_text('print("noise")\nprint(\'{"ok": false, "message": "closed"}\')\n')
    with patch.object(buxfer_server, "LOGIN_SCRIPT", str(script)):
        assert run(buxfer_server.run_login_script()) == (False, "closed")


def test_run_login_script_crash(tmp_path):
    script = tmp_path / "fake_login.py"
    script.write_text("import sys; sys.exit(3)\n")
    with patch.object(buxfer_server, "LOGIN_SCRIPT", str(script)):
        ok, message = run(buxfer_server.run_login_script())
    assert not ok and "exit code 3" in message


def test_raw_with_details_adds_details_key():
    detail = {"id": 7, "memo": "note", "currency": None, "isSplit": False, "account": {"id": 1}, "__ts": 1}
    with patch.object(buxfer_server, "make_buxfer_request", AsyncMock(return_value=LISTING)), \
         patch.object(buxfer_apix, "fetch_transaction", AsyncMock(return_value=detail)):
        out = json.loads(run(buxfer_server.tx_transactions(raw=True, details=True)))
    d = out["transactions"][0]["details"]
    assert d["memo"] == "note" and "account" not in d and "__ts" not in d


def test_raw_with_details_without_session_keeps_raw_output():
    with patch.object(credentials, "get_session", return_value=""), \
         patch.object(buxfer_server, "make_buxfer_request", AsyncMock(return_value=LISTING)):
        out = json.loads(run(buxfer_server.tx_transactions(raw=True, details=True)))
    assert "details" not in out["transactions"][0]
    assert "txSetSession" in out["detailsNote"]


# === sign-in also reports the API token ===

def _signed_in():
    return patch.object(buxfer_server, "run_login_script", AsyncMock(return_value=(True, "Signed in")))


def test_set_session_reports_missing_token():
    with patch.object(credentials, "get_session", return_value=""), _signed_in(), \
         patch.object(credentials, "token_source", return_value=""), \
         patch.object(credentials, "get_token", return_value=""):
        out = run(buxfer_server.tx_set_session())
    assert "No Buxfer API token" in out


def test_set_session_reports_keyring_token_ok():
    with patch.object(credentials, "get_session", return_value=""), _signed_in(), \
         patch.object(credentials, "token_source", return_value="keyring"), \
         patch.object(buxfer_server, "make_buxfer_request", AsyncMock(return_value={"response": {"tags": []}})):
        out = run(buxfer_server.tx_set_session())
    assert "API token OK (from the OS keyring)" in out


def test_set_session_reports_plain_text_token():
    with patch.object(credentials, "get_session", return_value=""), _signed_in(), \
         patch.object(credentials, "token_source", return_value="config"), \
         patch.object(buxfer_server, "make_buxfer_request", AsyncMock(return_value={})):
        out = run(buxfer_server.tx_set_session())
    assert "plain text" in out


def test_set_session_reports_refused_token():
    with patch.object(credentials, "get_session", return_value=""), _signed_in(), \
         patch.object(credentials, "token_source", return_value="keyring"), \
         patch.object(buxfer_server, "make_buxfer_request", AsyncMock(side_effect=ValueError("ERROR: bad token"))):
        out = run(buxfer_server.tx_set_session())
    assert "refused" in out and "bad token" not in out


def test_token_source():
    kr = FakeKeyring({("buxfer-mcp", "api-token"): "t"})
    with patch.object(credentials, "keyring", kr):
        assert credentials.token_source() == "keyring"
    with patch.object(credentials, "keyring", None), patch.dict(os.environ, {"BUXFER_TOKEN": "t"}):
        assert credentials.token_source() == "config"


def test_token_read_on_every_request():
    """Saving or deleting the token in the keyring applies without a restart."""
    kr = FakeKeyring({})
    seen = []

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None):
            seen.append(params["token"])
            return httpx.Response(200, json={"response": {"status": "OK"}}, request=httpx.Request("GET", url))

    with patch.object(credentials, "keyring", kr), patch.dict(os.environ, {}, clear=True), \
         patch("httpx.AsyncClient", return_value=Client()):
        with pytest.raises(ValueError):
            run(buxfer_server.make_buxfer_request("GET", "tags"))
        kr.set_password("buxfer-mcp", "api-token", "new-token")
        run(buxfer_server.make_buxfer_request("GET", "tags"))
    assert seen == ["new-token"]
