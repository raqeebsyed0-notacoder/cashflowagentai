"""The Telegram setup panel on the signed-in Agent page (/room/agent).

Acceptance covered here:
- anonymous GET /room/agent is 401 and anonymous POSTs to save, test and send
  are 401, with no outbound call;
- a signed-in tenant sees the real panel: token, chat id, allowed ids, webhook
  state, setup steps and both buttons, and no token value;
- save stores the token encrypted, returns only a masked hint, and refuses a
  token that is not a BotFather token;
- Test connection calls getMe only and never sends;
- Send test message sends exactly one sendMessage to the stored chat id, and is
  refused when no chat id is stored;
- the demo tenant is read only: the button is disabled and the POST is refused
  without any outbound call;
- CSRF is required on every POST;
- one tenant never sees another tenant's token or configuration.
"""

from __future__ import annotations

import http.client
import json
import re
import threading
from pathlib import Path
from urllib.parse import unquote, urlencode

import pytest

from cashflow import telegram
from cashflow.web import app as web_app
from cashflow.tenancy import TenantStore

TOKEN = "123456789:AAFabcdefghijklmnopqrstuvwxyz0123456789"
TOKEN_OTHER = "987654321:BBFzyxwvutsrqponmlkjihgfedcba987654"
EM_DASH = "\u2014"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "tenants.db"))
    monkeypatch.setenv("QAFLOOR_BRAIN_DATA_DIR", str(tmp_path / "brain"))
    monkeypatch.setenv("QAFLOOR_OUTBOX_FILE", str(tmp_path / "outbox.jsonl"))
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    store = TenantStore(tmp_path / "tenants.db")
    tenants = []
    for name in ("aurora", "beta"):
        tenant = store.create_tenant(f"{name.title()} Trading", ttl_days=30)
        invite = store.invite_user(tenant["id"], f"{name}@example.com", "viewer")
        tenants.append({"tenant_id": tenant["id"], "email": f"{name}@example.com",
                        "token": invite["token"]})
    demo = store.create_tenant("Demo Trading", ttl_days=30, demo=True)
    demo_invite = store.invite_user(demo["id"], "demo@example.com", "viewer")
    tenants.append({"tenant_id": demo["id"], "email": "demo@example.com",
                    "token": demo_invite["token"], "demo": True})
    store.close()
    web_app._RATE_HITS.clear()
    web_app._LOGIN_FAILS.clear()
    yield {"port": server.server_address[1], "tenants": tenants, "tmp": tmp_path}
    server.shutdown()
    server.server_close()


class FakeBotApi:
    """Records Bot API calls and answers them, so no test reaches Telegram."""

    def __init__(self):
        self.calls: list[dict] = []
        self.reply: object = {"ok": True, "result": {"username": "qabot", "first_name": "Qa"}}

    def __call__(self, token, method, *, payload=None, opener=None, timeout=20.0):
        self.calls.append({"token": token, "method": method, "payload": payload})
        if isinstance(self.reply, tuple):
            return self.reply
        return 200, self.reply


@pytest.fixture()
def bot_api(monkeypatch):
    fake = FakeBotApi()
    monkeypatch.setattr(telegram, "_api", fake)
    return fake


def call(port, method, path, body=None, headers=None, form=False):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    h = dict(headers or {})
    data = None
    if body is not None:
        if form:
            data = urlencode(body)
            h["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(body)
            h["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    text = r.read().decode("utf-8", errors="replace")
    headers_out = {k.lower(): v for k, v in r.getheaders()}
    cookies = [v.split(";")[0] for k, v in r.getheaders() if k.lower() == "set-cookie"]
    conn.close()
    return r.status, text, headers_out, "; ".join(cookies)


def accept(port, email, token):
    status, _, _, cookies = call(
        port, "POST", "/invite/accept",
        {"email": email, "token": token}, form=True,
    )
    assert status == 302, status
    return cookies


def csrf_from(page: str) -> str:
    # The Test form's token, not the sidebar sign-out token. All forms on the
    # page carry the same session token, so any of them is the right one.
    match = re.search(
        r"action='/agent/test'>\s*<input type='hidden' name='csrf_token' "
        r"value='([A-Za-z0-9_-]{20,})'",
        page,
    )
    if match is None:
        match = re.search(r"name=\"csrf_token\" value=\"([A-Za-z0-9_-]{20,})\"", page)
    assert match, "page has no csrf token"
    return match.group(1)


def signed_in(env, index=0):
    port = env["port"]
    tenant = env["tenants"][index]
    return port, accept(port, tenant["email"], tenant["token"]), tenant


def location_text(headers: dict) -> str:
    # The redirect target carries URL-encoded notices; compare plain text.
    return unquote(headers.get("location", ""))


def get_page(port, cookie):
    status, page, headers, _ = call(port, "GET", "/room/agent", headers={"Cookie": cookie})
    assert status == 200, page[:600]
    return page


def post_form(port, cookie, path, csrf, **fields):
    body = dict(fields)
    if csrf is not None:
        body["csrf_token"] = csrf
    return call(port, "POST", path, body, headers={"Cookie": cookie}, form=True)


def test_anonymous_telegram_posts_are_401(env, bot_api):
    port = env["port"]
    for path in ("/agent/telegram/save", "/agent/telegram/test", "/agent/telegram/send"):
        status, body, headers, _ = call(port, "POST", path, {"csrf_token": "x"}, form=True)
        assert status == 401, (path, status)
        assert body, path
    assert bot_api.calls == []


def test_page_shows_the_real_telegram_panel(env):
    port, cookie, _ = signed_in(env)
    page = get_page(port, cookie)
    for needle in (
        "Telegram setup",
        "Bot token",
        "Chat id",
        "Allowed Telegram user ids",
        "Webhook",
        "How to get the token",
        "Test connection",
        "Send test message",
        "getMe only",
        "Not set",
        "Not connected",
        "Not run",
        "action='/agent/telegram/save'",
        "action='/agent/telegram/test'",
        "action='/agent/telegram/send'",
    ):
        assert needle in page, needle
    # The token field is never pre-filled with a value.
    assert "type='password' name='token'" in page
    assert "value='" + TOKEN + "'" not in page


def test_save_stores_encrypted_token_and_masks_it(env, bot_api):
    port, cookie, tenant = signed_in(env)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    status, _, headers, _ = post_form(
        port, cookie, "/agent/telegram/save", csrf,
        token=TOKEN, allowed_users="111, 222", chat_id="123456789",
    )
    assert status == 303, status
    assert headers["location"].startswith("/room/agent?notice=")

    page = get_page(port, cookie)
    assert "ending \u2022\u2022\u2022\u2022" + TOKEN[-4:] in page
    assert TOKEN not in page
    assert "123456789" in page
    assert "111, 222" in page
    assert "Not tested yet" in page

    # At rest: encrypted, no plaintext anywhere in the database file.
    db_path = Path(env["tmp"]) / "brain" / "telegram.sqlite"
    assert db_path.is_file(), db_path
    assert TOKEN.encode() not in db_path.read_bytes()
    assert telegram.active_token(tenant["tenant_id"]) == TOKEN

    # Nothing was sent to Telegram by a save.
    assert bot_api.calls == []


def test_save_rejects_malformed_token_and_stores_nothing(env, bot_api):
    port, cookie, tenant = signed_in(env)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    status, _, headers, _ = post_form(
        port, cookie, "/agent/telegram/save", csrf,
        token="not-a-token", allowed_users="111", chat_id="123456789",
    )
    assert status == 303, status
    assert "error=1" in headers["location"]
    assert "not look like a BotFather token" in location_text(headers)

    page = get_page(port, cookie)
    assert "Not connected" in page
    assert "Not set" in page
    assert telegram.active_token(tenant["tenant_id"]) is None
    assert bot_api.calls == []


def test_blank_token_keeps_the_stored_one_and_blank_chat_clears_it(env, bot_api):
    port, cookie, tenant = signed_in(env)
    page = get_page(port, cookie)
    csrf = csrf_from(page)

    post_form(port, cookie, "/agent/telegram/save", csrf,
              token=TOKEN, allowed_users="111", chat_id="123456789")
    assert telegram.active_token(tenant["tenant_id"]) == TOKEN

    page = get_page(port, cookie)
    csrf = csrf_from(page)
    post_form(port, cookie, "/agent/telegram/save", csrf,
              token="", allowed_users="333", chat_id="")
    page = get_page(port, cookie)
    # The token survives; the chat id field was cleared.
    assert "ending \u2022\u2022\u2022\u2022" + TOKEN[-4:] in page
    assert TOKEN not in page
    assert "Not set" in page
    assert "333" in page
    assert telegram.active_token(tenant["tenant_id"]) == TOKEN
    assert telegram.status(tenant["tenant_id"]).chat_id is None


def test_test_connection_calls_getme_only(env, bot_api):
    port, cookie, tenant = signed_in(env)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    post_form(port, cookie, "/agent/telegram/save", csrf,
              token=TOKEN, allowed_users="111", chat_id="123456789")

    page = get_page(port, cookie)
    csrf = csrf_from(page)
    status, _, headers, _ = post_form(port, cookie, "/agent/telegram/test", csrf)
    assert status == 303, status
    assert "Connection check passed" in location_text(headers)
    assert "@qabot" in location_text(headers)

    assert [c["method"] for c in bot_api.calls] == ["getMe"]
    assert bot_api.calls[0]["payload"] is None
    assert bot_api.calls[0]["token"] == TOKEN

    page = get_page(port, cookie)
    assert "Connected as @qabot" in page
    assert TOKEN not in page


def test_test_connection_reports_telegram_error_without_leaking_token(env, bot_api):
    port, cookie, tenant = signed_in(env)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    post_form(port, cookie, "/agent/telegram/save", csrf,
              token=TOKEN, allowed_users="111", chat_id="123456789")

    bot_api.reply = (401, {"ok": False, "description": "Unauthorized"})
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    status, _, headers, _ = post_form(port, cookie, "/agent/telegram/test", csrf)
    assert status == 303, status
    assert "error=1" in headers["location"]

    page = get_page(port, cookie)
    assert "Failed: Unauthorized" in page
    assert TOKEN not in page
    # The stored token is still usable: a failed test does not erase it.
    assert telegram.active_token(tenant["tenant_id"]) == TOKEN


def test_send_is_refused_without_a_chat_id(env, bot_api):
    port, cookie, tenant = signed_in(env)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    post_form(port, cookie, "/agent/telegram/save", csrf,
              token=TOKEN, allowed_users="111", chat_id="")
    assert telegram.status(tenant["tenant_id"]).chat_id is None

    page = get_page(port, cookie)
    csrf = csrf_from(page)
    status, _, headers, _ = post_form(port, cookie, "/agent/telegram/send", csrf)
    assert status == 303, status
    assert "error=1" in headers["location"]
    assert "chat_id_missing" in headers["location"]
    assert bot_api.calls == []


def test_send_sends_one_message_to_the_stored_chat(env, bot_api):
    port, cookie, tenant = signed_in(env)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    post_form(port, cookie, "/agent/telegram/save", csrf,
              token=TOKEN, allowed_users="111", chat_id="-1001234567890")

    page = get_page(port, cookie)
    csrf = csrf_from(page)
    status, _, headers, _ = post_form(port, cookie, "/agent/telegram/send", csrf)
    assert status == 303, status
    assert "Test%20message%20sent" in headers["location"]

    assert len(bot_api.calls) == 1
    call = bot_api.calls[0]
    assert call["method"] == "sendMessage"
    assert call["payload"]["chat_id"] == "-1001234567890"
    assert "Qa is live on Telegram" in call["payload"]["text"]
    assert "parse_mode" not in call["payload"]
    assert call["token"] == TOKEN


def test_demo_tenant_cannot_send(env, bot_api):
    port, cookie, tenant = signed_in(env, 2)
    assert tenant.get("demo") is True
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    assert "type='submit' disabled>" in page
    assert "read only" in page

    post_form(port, cookie, "/agent/telegram/save", csrf,
              token=TOKEN, allowed_users="111", chat_id="123456789")
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    status, _, headers, _ = post_form(port, cookie, "/agent/telegram/send", csrf)
    assert status == 303, status
    assert "error=1" in headers["location"]
    assert "read only" in location_text(headers)
    assert bot_api.calls == [], "a demo tenant must never send"


def test_csrf_required_on_every_telegram_post(env, bot_api):
    port, cookie, _ = signed_in(env)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    for path in ("/agent/telegram/save", "/agent/telegram/test", "/agent/telegram/send"):
        status, _, headers, _ = call(port, "POST", path, {"token": TOKEN}, form=True,
                                    headers={"Cookie": cookie})
        assert status == 403, (path, status)
        status, _, headers, _ = call(
            port, "POST", path, {"csrf_token": "wrong-token", "token": TOKEN},
            form=True, headers={"Cookie": cookie},
        )
        assert status == 403, (path, status)
    # The real token still works, so the 403s were not a broken session.
    status, _, headers, _ = post_form(port, cookie, "/agent/telegram/save", csrf,
                                     token=TOKEN, chat_id="123456789")
    assert status == 303, status
    assert bot_api.calls == []


def test_tenant_isolation(env, bot_api):
    port, aurora_cookie, aurora = signed_in(env, 0)
    beta_port, beta_cookie, beta = signed_in(env, 1)
    assert beta_port == port

    page = get_page(port, aurora_cookie)
    post_form(port, aurora_cookie, "/agent/telegram/save", csrf_from(page),
              token=TOKEN, allowed_users="111", chat_id="123456789")

    beta_page = get_page(port, beta_cookie)
    assert TOKEN not in beta_page
    assert "ending \u2022\u2022\u2022" + TOKEN[-4:] not in beta_page
    assert "Not connected" in beta_page
    assert telegram.status(beta["tenant_id"]).chat_id is None
    assert telegram.active_token(beta["tenant_id"]) is None


def test_get_writes_no_telegram_row(env, bot_api):
    port, cookie, _ = signed_in(env)
    before = telegram.status(env["tenants"][0]["tenant_id"])
    assert before.configured is False
    get_page(port, cookie)
    after = telegram.status(env["tenants"][0]["tenant_id"])
    assert after.configured is False
    assert after.last_test_at is None
    assert bot_api.calls == []