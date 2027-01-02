"""Lane G: one customer's own Telegram bot, answered by the Lead with the
same memory as the portal.

Acceptance covered here:

* the Agent page offers create with QR and paste a token, lists the allowed
  user ids, says the bot cannot approve, and never prints a token;
* create with QR runs the Hermes Desktop pairing, stores the token encrypted,
  clears the pairing, and refuses to store anything while the bot is not
  created;
* a pasted token plus allowed user ids works and the bot answers;
* an unknown user is refused and is never answered;
* an approval request is refused with a portal link and records no decision;
* a voice note is transcribed and answered; a voice note from an unknown user
  is refused before transcription;
* the bot uses the portal thread and brain, so a message asked on Telegram is
  in the portal thread and invisible to another customer;
* the poll offset advances, so a message is answered once;
* the demo tenant is never polled or sent;
* the check endpoint requires a sign-in and CSRF, and every bot action goes
  through the tenant the bot belongs to, never the message.

No test reaches Telegram: every Bot API call is a fake. No real send happens.
"""

from __future__ import annotations

import http.client
import json
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urlencode

import pytest

REPO_TESTS = Path(__file__).resolve().parents[1]
if str(REPO_TESTS) not in sys.path:
    sys.path.insert(0, str(REPO_TESTS))

from cryptography.fernet import Fernet

from cashflow import telegram, telegram_bot, tenant_brain  # noqa: E402
from cashflow.web import app as web_app  # noqa: E402
from cashflow.tenancy import TenantStore  # noqa: E402
from invite_flow import accept_invite, tenant_cookies  # noqa: E402
from preflight_helpers import multipart, onboard_cookie  # noqa: E402

# Synthetic test tokens only; none of these is a real credential.
TOKEN = "123456789:AAF1234567890abcdefghijklmnopqrstuvwxyz"
TOKEN_OTHER = "987654321:BBF9876543210zyxwvutsrqponmlkjihgfedcba"
TOKEN_DEMO = "555000111:CCQ0000000000abcdefghijklmnopqrstuv"
PAIRING_POLL_TOKEN = "pair-poll-token-should-not-be-served"
VOICE_BYTES = b"RIFF....WAVEfake voice bytes"


# --------------------------------------------------------------------------- #
# the fake Bot API
# --------------------------------------------------------------------------- #

class FakeTelegram:
    """Records Bot API calls and answers them. No network, no real send."""

    def __init__(self) -> None:
        self.queue: list[tuple[int, dict]] = []
        self.sent: list[tuple[str, str, str]] = []
        self.calls: list[tuple[str, str]] = []

    def enqueue(self, update: dict) -> None:
        self.queue.append((int(update["update_id"]), update))

    def __call__(self, token, method, *, payload=None, opener=None, timeout=20.0):
        self.calls.append((token, method))
        if method == "getUpdates":
            offset = int((payload or {}).get("offset") or 0)
            items = [u for uid, u in self.queue if uid >= offset]
            return 200, {"ok": True, "result": items}
        if method == "getMe":
            return 200, {"ok": True, "result": {"username": "qabot",
                                               "first_name": "Qa"}}
        if method == "sendMessage":
            self.sent.append((token, str((payload or {}).get("chat_id")),
                              str((payload or {}).get("text"))))
            return 200, {"ok": True, "result": {"message_id": len(self.sent)}}
        if method == "getFile":
            return 200, {"ok": True, "result": {"file_path": "documents/voice.oga"}}
        return 200, {"ok": True, "result": {}}

    def messages_for(self, token: str) -> list[tuple[str, str]]:
        return [(chat_id, text) for tok, chat_id, text in self.sent if tok == token]

    def sent_texts(self, token: str) -> list[str]:
        return [text for _chat, text in self.messages_for(token)]


class _FakeResponse:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakePairing:
    def __init__(self, pairing_id, poll_token, suggested_username,
                 deep_link, qr_payload, expires_at=None):
        self.pairing_id = pairing_id
        self.poll_token = poll_token
        self.suggested_username = suggested_username
        self.deep_link = deep_link
        self.qr_payload = qr_payload
        self.expires_at = expires_at
        self.poll_token_attr = poll_token


class FakeManagedPairing:
    """Stands in for hermes_cli.telegram_managed_bot in the tests."""

    TelegramPairing = FakePairing

    def __init__(self) -> None:
        self.creates = 0
        self.polls = 0
        self.ready_after = 1

    def create_pairing(self, timeout=10.0):
        self.creates += 1
        return FakePairing(
            pairing_id="pair-1",
            poll_token=PAIRING_POLL_TOKEN,
            suggested_username="qabot",
            deep_link="https://t.me/qabot",
            qr_payload="QR-PAYLOAD",
        )

    def poll_pairing_result_once(self, api_url, pairing, timeout=10.0):
        self.polls += 1
        if self.polls < self.ready_after:
            return None
        return SimpleNamespace(token=TOKEN, bot_username="qabot",
                              owner_user_id=111)


# --------------------------------------------------------------------------- #
# fixture
# --------------------------------------------------------------------------- #

@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "tenants.db"))
    monkeypatch.setenv("QAFLOOR_BRAIN_DATA_DIR", str(tmp_path / "brain"))
    monkeypatch.setenv("QAFLOOR_OUTBOX_FILE", str(tmp_path / "outbox.jsonl"))
    monkeypatch.setenv("QAFLOOR_PUBLIC_BASE_URL", "https://portal.example.test")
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

    fake = FakeTelegram()
    monkeypatch.setattr(telegram, "_api", fake)
    monkeypatch.setattr(telegram.urllib.request, "urlopen",
                        lambda request, timeout=None: _FakeResponse(VOICE_BYTES))
    yield {"port": server.server_address[1], "tenants": tenants,
           "tmp": tmp_path, "fake": fake, "store": store}
    server.shutdown()
    server.server_close()


@pytest.fixture()
def attach_fake(env):
    """The fake Bot API these tests record calls and replies on."""
    return env["fake"]


@pytest.fixture()
def fake_module(monkeypatch):
    fake = FakeManagedPairing()
    monkeypatch.setattr(telegram_bot, "_managed_bot_module", lambda: fake)
    return fake


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #

def call(port, method, path, body=None, headers=None, form=False):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    h = dict(headers or {})
    data = None
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            data = body
            h.setdefault("Content-Type", headers.get("Content-Type", "application/octet-stream"))
        elif form:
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
    status, _, cookies = accept_invite(port, email, token)
    assert status == 302, status
    return cookies


def csrf_from(page: str) -> str:
    match = re.search(r"name=['\"]csrf_token['\"] value=['\"]([A-Za-z0-9_-]{20,})['\"]",
                      page)
    if match is None:
        match = re.search(r"value=['\"]([A-Za-z0-9_-]{20,})['\"]",
                          page)
    assert match, "page has no csrf token"
    return match.group(1)


def signed_in(env, index=0):
    port = env["port"]
    tenant = env["tenants"][index]
    return port, accept(port, tenant["email"], tenant["token"]), tenant


def get_page(port, cookie):
    status, page, _, _ = call(port, "GET", "/room/agent", headers={"Cookie": cookie})
    assert status == 200, page[:600]
    return page


def post_form(port, cookie, path, csrf, **fields):
    body = dict(fields)
    if csrf is not None:
        body["csrf_token"] = csrf
    return call(port, "POST", path, body, headers={"Cookie": cookie}, form=True)


def location_text(headers: dict) -> str:
    return unquote(headers.get("location", ""))


def onboard(port, cookie, index=0):
    """Upload the real preflight basis through the real route."""
    page = call(port, "GET", "/chat", headers={"Cookie": cookie})[1]
    csrf = csrf_from(page)
    body, headers = multipart({"csrf_token": csrf}, "basis.csv",
                              preflight_csv())
    headers["Cookie"] = cookie
    status, page, _, _ = call(port, "POST", "/preflight/upload", body,
                             headers=headers, form=False)
    assert status == 200, page[:500]
    return page


def preflight_csv() -> str:
    from cashflow import preflight
    return preflight.TEMPLATE_CSV


def chat_json(port, cookie, message, csrf):
    return call(port, "POST", "/chat", {"message": message, "csrf_token": csrf},
                headers={"Cookie": cookie})


def update(update_id: int, user_id: int, text: str | None = None,
           voice: bool = False) -> dict:
    message = {
        "message_id": update_id,
        "from": {"id": user_id, "is_bot": False, "first_name": "Test"},
        "chat": {"id": user_id, "type": "private"},
    }
    if voice:
        message["voice"] = {"file_id": f"voice-{update_id}", "duration": 2}
    else:
        message["text"] = text
    return {"update_id": update_id, "message": message}


def save_bot(port, cookie, csrf, token=TOKEN, allowed="111", chat_id="111"):
    status, _, headers, _ = post_form(
        port, cookie, "/agent/telegram/save", csrf,
        token=token, allowed_users=allowed, chat_id=chat_id,
    )
    assert status == 303, status
    return headers


# --------------------------------------------------------------------------- #
# the page
# --------------------------------------------------------------------------- #

def test_agent_page_offers_qr_and_paste_and_states_the_rules(env, attach_fake):
    port, cookie, _ = signed_in(env)
    page = get_page(port, cookie)
    for needle in (
        "Bot token",
        "Allowed Telegram user ids",
        "Polling",
        "Check for new messages",
        "The bot cannot approve",
        "Only the user ids you added can use it",
        "Voice notes",
        "same Lead and the same memory",
        "action='/agent/telegram/create'",
        "action='/agent/telegram/check'",
        "How to get the token",
        "@BotFather",
    ):
        assert needle in page, needle
    assert TOKEN not in page
    assert PAIRING_POLL_TOKEN not in page


def test_create_with_qr_requires_csrf_and_sign_in(env, attach_fake, fake_module):
    port, cookie, _ = signed_in(env)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    # No session: 401.
    status, body, _, _ = call(port, "POST", "/agent/telegram/create",
                             {"csrf_token": csrf}, form=True)
    assert status == 401
    # Bad CSRF: 403, and no pairing started.
    status, _, headers, _ = post_form(port, cookie, "/agent/telegram/create",
                                    "wrong-token")
    assert status == 403
    assert fake_module.creates == 0
    # Good CSRF: 303 to the page with the waiting notice.
    status, _, headers, _ = post_form(port, cookie, "/agent/telegram/create", csrf)
    assert status == 303
    assert "Bot creation started" in location_text(headers)
    assert fake_module.creates == 1
    page = get_page(port, cookie)
    assert "QR-PAYLOAD" in page
    assert "Create your bot with the QR code" in page
    assert PAIRING_POLL_TOKEN not in page
    assert "Check when the bot is created" in page


def test_create_poll_stores_encrypted_token_and_clears_pairing(env, attach_fake,
                                                             fake_module):
    port, cookie, tenant = signed_in(env)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    fake_module.ready_after = 2
    post_form(port, cookie, "/agent/telegram/create", csrf)

    # Still waiting: nothing is stored, the pairing stays.
    status, _, headers, _ = post_form(port, cookie, "/agent/telegram/create/poll", csrf)
    assert status == 303
    assert "not created yet" in location_text(headers)
    assert telegram.active_token(tenant["tenant_id"]) is None
    assert telegram.get_pairing(tenant["tenant_id"]) is not None

    # The customer created the bot; the next poll stores it.
    fake_module.ready_after = 2
    status, _, headers, _ = post_form(port, cookie, "/agent/telegram/create/poll", csrf)
    assert status == 303
    assert "Bot created and connected as @qabot" in location_text(headers)
    assert telegram.active_token(tenant["tenant_id"]) == TOKEN
    assert telegram.get_pairing(tenant["tenant_id"]) is None
    assert telegram.status(tenant["tenant_id"]).bot_username == "qabot"
    assert telegram.status(tenant["tenant_id"]).pairing_waiting is False

    # At rest the token is encrypted and never in the page.
    db_path = Path(env["tmp"]) / "brain" / "telegram.sqlite"
    assert db_path.is_file()
    assert TOKEN.encode() not in db_path.read_bytes()
    page = get_page(port, cookie)
    assert TOKEN not in page
    assert PAIRING_POLL_TOKEN not in page
    assert "ending \u2022\u2022\u2022\u2022" + TOKEN[-4:] in page


def test_paste_token_and_allowed_ids_then_answers(env, attach_fake):
    port, cookie, tenant = signed_in(env)
    onboard(port, cookie)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    save_bot(port, cookie, csrf, token=TOKEN, allowed="111, 222", chat_id="111")

    fake = attach_fake
    fake.enqueue(update(101, 111, "what is my lowest balance"))
    status, _, headers, _ = post_form(port, cookie, "/agent/telegram/check", csrf)
    assert status == 303
    sent = fake.sent_texts(TOKEN)
    assert sent, "the allowed user should get an answer"
    assert "lowest" in sent[-1].lower() or "balance" in sent[-1].lower()
    # The answer is in the portal thread, the same memory.
    page = call(port, "GET", "/chat", headers={"Cookie": cookie})[1]
    assert "what is my lowest balance" in page
    assert len(fake.calls) >= 1


def test_unknown_user_is_refused_and_not_answered(env, attach_fake):
    port, cookie, tenant = signed_in(env)
    onboard(port, cookie)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    save_bot(port, cookie, csrf, token=TOKEN, allowed="111", chat_id="111")

    fake = attach_fake
    fake.enqueue(update(201, 999, "what is my lowest balance"))
    post_form(port, cookie, "/agent/telegram/check", csrf)
    sent = fake.sent_texts(TOKEN)
    assert sent, "the unknown user still gets a refusal"
    assert "not connected to your team" in sent[-1]
    # No answer was produced for the unknown user: no forecast reply.
    assert not any("lowest" in text.lower() for text in sent)
    # The question is not in the thread: only the portal's own messages are.
    page = call(port, "GET", "/chat", headers={"Cookie": cookie})[1]
    assert "what is my lowest balance" not in page


def test_approval_request_is_refused_with_portal_link_and_records_nothing(env,
                                                                          attach_fake):
    port, cookie, tenant = signed_in(env)
    onboard(port, cookie)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    save_bot(port, cookie, csrf, token=TOKEN, allowed="111", chat_id="111")

    fake = attach_fake
    fake.enqueue(update(301, 111, "approve the pack"))
    post_form(port, cookie, "/agent/telegram/check", csrf)
    sent = fake.sent_texts(TOKEN)
    assert sent
    assert "cannot approve" in sent[-1]
    assert "https://portal.example.test/portal" in sent[-1]
    # No decision was recorded in the tenant database.
    store = TenantStore(Path(env["tmp"]) / "tenants.db")
    try:
        assert store.list_approvals(tenant["tenant_id"]) == []
    finally:
        store.close()


def test_voice_note_is_transcribed_and_answered(env, attach_fake):
    port, cookie, tenant = signed_in(env)
    onboard(port, cookie)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    save_bot(port, cookie, csrf, token=TOKEN, allowed="111", chat_id="111")

    fake = attach_fake
    fake.enqueue(update(401, 111, voice=True))
    calls = []

    def transcriber(_data):
        calls.append(_data)
        return {"ok": True, "text": "what is my lowest balance"}

    result = telegram_bot.poll_once(
        tenant["tenant_id"],
        answer=lambda text, tid: web_app._answer_tenant_text(tid, text),
        transcriber=transcriber,
        timeout=1,
    )
    assert result["ok"] and result["handled"] == 1, result
    assert calls == [VOICE_BYTES]
    sent = fake.sent_texts(TOKEN)
    assert sent and "lowest" in sent[-1].lower()


def test_voice_from_unknown_user_is_refused_before_transcription(env, attach_fake):
    port, cookie, tenant = signed_in(env)
    onboard(port, cookie)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    save_bot(port, cookie, csrf, token=TOKEN, allowed="111", chat_id="111")

    fake = attach_fake
    fake.enqueue(update(402, 999, voice=True))
    calls = []

    def transcriber(_data):
        calls.append(_data)
        return {"ok": True, "text": "what is my lowest balance"}

    result = telegram_bot.poll_once(
        tenant["tenant_id"],
        answer=lambda text, tid: web_app._answer_tenant_text(tid, text),
        transcriber=transcriber,
        timeout=1,
    )
    assert result["ok"] and result["handled"] == 1, result
    assert calls == [], "an unknown user's voice note must not be transcribed"
    sent = fake.sent_texts(TOKEN)
    assert sent and "not connected to your team" in sent[-1]


def test_same_memory_as_portal_and_isolated_from_other_tenant(env, attach_fake):
    port, cookie, aurora = signed_in(env, 0)
    _, beta_cookie, beta = signed_in(env, 1)
    onboard(port, cookie)
    onboard(port, beta_cookie)
    chat_page = call(port, "GET", "/chat", headers={"Cookie": cookie})[1]
    chat_csrf = csrf_from(chat_page)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    save_bot(port, cookie, csrf, token=TOKEN, allowed="111", chat_id="111")

    fake = attach_fake
    # First a portal question, so the thread and basis are the portal's.
    status, payload, _, _ = chat_json(port, cookie, "what is my lowest balance",
                                    chat_csrf)
    assert status == 200, payload
    payload = json.loads(payload)
    assert payload.get("ok"), payload
    # Then the same question from Telegram, which must use the same thread.
    fake.enqueue(update(501, 111, "what is my lowest balance"))
    post_form(port, cookie, "/agent/telegram/check", csrf)
    assert fake.sent_texts(TOKEN)

    # A new portal session (fresh request) sees the Telegram exchange.
    new_page = call(port, "GET", "/chat", headers={"Cookie": cookie})[1]
    assert "what is my lowest balance" in new_page
    # The other customer never sees it.
    beta_page = call(port, "GET", "/chat", headers={"Cookie": beta_cookie})[1]
    assert "what is my lowest balance" not in beta_page
    # And the other tenant has no bot, so nothing was sent as its token.
    assert all(tok != TOKEN_OTHER for tok, _chat, _text in fake.sent)


def test_poll_offset_advances_and_does_not_republish(env, attach_fake):
    port, cookie, tenant = signed_in(env)
    onboard(port, cookie)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    save_bot(port, cookie, csrf, token=TOKEN, allowed="111", chat_id="111")

    fake = attach_fake
    fake.enqueue(update(601, 111, "what is my lowest balance"))
    post_form(port, cookie, "/agent/telegram/check", csrf)
    assert len(fake.sent_texts(TOKEN)) == 1

    # Same update id, new offset: it must not be delivered again.
    post_form(port, cookie, "/agent/telegram/check", csrf)
    assert len(fake.sent_texts(TOKEN)) == 1, "a message must be answered once"

    # The stored offset is past the update id.
    db_path = Path(env["tmp"]) / "brain" / "telegram.sqlite"
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT poll_offset FROM telegram_config WHERE tenant_id = ?",
            (tenant["tenant_id"],),
        ).fetchone()
    finally:
        conn.close()
    assert row is not None and row[0] == 602


def test_demo_tenant_is_not_polled_or_sent(env, attach_fake):
    port, cookie, demo = signed_in(env, 2)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    save_bot(port, cookie, csrf, token=TOKEN_DEMO, allowed="111", chat_id="111")

    fake = attach_fake
    fake.enqueue(update(701, 111, "what is my lowest balance"))
    status, _, headers, _ = post_form(port, cookie, "/agent/telegram/check", csrf)
    assert status == 303
    assert "error=1" in headers["location"]
    assert fake.sent_texts(TOKEN_DEMO) == [], "a demo tenant must never send"
    assert telegram_bot.poll_once(
        demo["tenant_id"],
        answer=lambda text, tid: "should not be used",
        demo=True,
        timeout=1,
    ) == {"ok": False, "reason": "demo_read_only"}


def test_check_requires_sign_in_and_csrf(env, attach_fake):
    port, cookie, _tenant = signed_in(env)
    # Anonymous: 401, no poll.
    status, _, _, _ = call(port, "POST", "/agent/telegram/check", {"csrf_token": "x"},
                          form=True)
    assert status == 401
    # Signed in but no CSRF: 403.
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    status, _, _, _ = call(port, "POST", "/agent/telegram/check",
                          {"token": TOKEN}, form=True, headers={"Cookie": cookie})
    assert status == 403
    # Wrong CSRF: 403.
    status, _, _, _ = post_form(port, cookie, "/agent/telegram/check",
                              "wrong-token", token=TOKEN)
    assert status == 403
    # The real token still works, so the 403s were not a broken session.
    save_bot(port, cookie, csrf, token=TOKEN, allowed="111", chat_id="111")
    onboard(port, cookie)
    status, _, headers, _ = post_form(port, cookie, "/agent/telegram/check", csrf)
    assert status == 303


def test_poll_loop_answers_and_stops(env, attach_fake):
    port, cookie, tenant = signed_in(env)
    onboard(port, cookie)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    save_bot(port, cookie, csrf, token=TOKEN, allowed="111", chat_id="111")
    telegram.set_polling(tenant["tenant_id"], False)

    fake = attach_fake
    fake.enqueue(update(901, 111, "what is my lowest balance"))
    stop = threading.Event()
    thread = threading.Thread(
        target=telegram_bot.poll_loop,
        args=(stop,),
        kwargs={
            "answer": lambda text, tid: web_app._answer_tenant_text(tid, text),
            "interval": 0.2,
            "timeout": 1,
        },
        daemon=True,
    )
    thread.start()
    deadline = time.time() + 10
    while time.time() < deadline and not fake.sent_texts(TOKEN):
        time.sleep(0.05)
    # Polling is off, so nothing is sent.
    assert fake.sent_texts(TOKEN) == []
    telegram.set_polling(tenant["tenant_id"], True)
    deadline = time.time() + 10
    while time.time() < deadline and len(fake.sent_texts(TOKEN)) < 1:
        time.sleep(0.05)
    stop.set()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert len(fake.sent_texts(TOKEN)) == 1, "the loop must answer once and stop"


def test_ignored_group_update_does_not_send(env, attach_fake):
    port, cookie, tenant = signed_in(env)
    onboard(port, cookie)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    save_bot(port, cookie, csrf, token=TOKEN, allowed="111", chat_id="111")

    fake = attach_fake
    group_update = {
        "update_id": 801,
        "message": {
            "message_id": 1,
            "from": {"id": 111},
            "chat": {"id": -1001234567890, "type": "supergroup"},
            "text": "what is my lowest balance",
        },
    }
    fake.enqueue(group_update)
    result = telegram_bot.poll_once(
        tenant["tenant_id"],
        answer=lambda text, tid: "should not be used",
        timeout=1,
    )
    assert result["ok"] and result["handled"] == 0, result
    assert fake.sent_texts(TOKEN) == []


# --------------------------------------------------------------------------- #
# helpers used by the tests
# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #
# FX-2: DFWM findings G-2, G-5, G-8, G-13 and F-9
# --------------------------------------------------------------------------- #

def test_pairing_poll_token_is_encrypted_at_rest(env, attach_fake):
    """G-2: the pairing poll token is Fernet at rest, not plaintext."""
    tenant = env["tenants"][0]
    telegram.save_pairing(tenant["tenant_id"], "pair-fx2", PAIRING_POLL_TOKEN,
                          "2099-01-01T00:00:00+00:00", "QR-PAYLOAD",
                          "https://t.me/qabot")
    conn = sqlite3.connect(telegram.db_path())
    try:
        stored = conn.execute(
            "SELECT pairing_poll_token FROM telegram_config WHERE tenant_id = ?",
            (tenant["tenant_id"],),
        ).fetchone()[0]
    finally:
        conn.close()
    raw = stored.encode() if isinstance(stored, str) else stored
    assert PAIRING_POLL_TOKEN.encode() not in raw, "poll token stored in plaintext"
    assert telegram.get_pairing(tenant["tenant_id"])[1] == PAIRING_POLL_TOKEN


def test_pairing_is_tenant_scoped(env, attach_fake):
    """G-2: a pairing belongs to one tenant; clear touches only that tenant."""
    aurora = env["tenants"][0]
    beta = env["tenants"][1]
    telegram.save_pairing(beta["tenant_id"], "pair-beta", "beta-poll-token",
                          "2099-01-01T00:00:00+00:00", "QR", "https://t.me/bot")
    assert telegram.get_pairing(aurora["tenant_id"]) is None
    telegram.clear_pairing(aurora["tenant_id"])
    assert telegram.get_pairing(beta["tenant_id"]) is not None
    telegram.save_pairing(aurora["tenant_id"], "pair-aurora", "aurora-poll-token",
                          "2099-01-01T00:00:00+00:00", "QR", "https://t.me/bot")
    assert telegram.get_pairing(beta["tenant_id"])[1] == "beta-poll-token"


def test_allowed_users_reports_rejected_parts(env, attach_fake):
    """G-13: '111, abc, 222' keeps the ids and names the rejected part."""
    port, cookie, tenant = signed_in(env)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    save_bot(port, cookie, csrf, token=TOKEN, allowed="111, abc, 222", chat_id="111")
    status = telegram.status(tenant["tenant_id"])
    assert status.allowed_users == ("111", "222")
    assert status.allowed_users_rejected == ("abc",)
    page = get_page(port, cookie)
    assert "Ignored: abc" in page


def test_telegram_create_accepts_csrf_header(env, attach_fake):
    """G-8: the X-CSRF-Token header is accepted; no token at all is 403."""
    port, cookie, _ = signed_in(env)
    page = get_page(port, cookie)
    csrf = csrf_from(page)
    status, _, headers, _ = call(
        port, "POST", "/agent/telegram/create", {},
        headers={"Cookie": cookie, "X-CSRF-Token": csrf},
    )
    assert status == 303, headers.get("location")
    status2, _, _, _ = call(port, "POST", "/agent/telegram/create", {},
                            headers={"Cookie": cookie})
    assert status2 == 403
    status3, _, _, _ = call(
        port, "POST", "/agent/telegram/create/poll", {},
        headers={"Cookie": cookie, "X-CSRF-Token": csrf},
    )
    assert status3 == 303


def test_poll_loop_isolates_a_hanging_tenant(env, attach_fake, monkeypatch):
    """G-5: a tenant that never returns does not stop the loop."""
    aurora = env["tenants"][0]
    beta = env["tenants"][1]
    for tenant, token in ((aurora, TOKEN), (beta, TOKEN_OTHER)):
        telegram.save_config(tenant_id=tenant["tenant_id"], token=token,
                             allowed_users="111", chat_id="111")
        telegram.set_polling(tenant["tenant_id"], True)
    fake = attach_fake
    release = threading.Event()
    real_get_updates = telegram.get_updates

    def hanging(tenant_id, **kwargs):
        if tenant_id == beta["tenant_id"]:
            release.wait(20)
            return {"ok": True, "updates": [], "next_offset": 0}
        return real_get_updates(tenant_id, **kwargs)

    monkeypatch.setattr(telegram, "get_updates", hanging)
    fake.enqueue(update(901, 111, "what is my lowest balance"))
    answered: list[str] = []
    stop = threading.Event()
    thread = threading.Thread(
        target=telegram_bot.poll_loop,
        args=(stop,),
        kwargs={"answer": lambda text, tid: answered.append(tid) or "ok",
                "interval": 0.2, "timeout": 1},
        daemon=True,
    )
    thread.start()
    deadline = time.time() + 10
    while time.time() < deadline and not answered:
        time.sleep(0.05)
    assert answered, "the healthy tenant must be answered while another hangs"
    assert thread.is_alive(), "the loop must still run with a hung tenant"
    stop.set()
    thread.join(5)
    assert not thread.is_alive()
    release.set()


def test_encryption_domains_rotate_independently(tmp_path, monkeypatch):
    """F-9: brain keys and Telegram keys are separate domains.

    Rotate one and the other still decrypts; both decrypt again after the
    domain that holds their data is re-keyed.
    """
    monkeypatch.setenv("QAFLOOR_BRAIN_DATA_DIR", str(tmp_path / "brain"))
    brain_key = Fernet.generate_key().decode()
    telegram_key = Fernet.generate_key().decode()
    monkeypatch.setenv("QAFLOOR_BRAIN_MASTER_KEY", brain_key)
    monkeypatch.delenv("QAFLOOR_TELEGRAM_MASTER_KEY", raising=False)
    brain_blob = tenant_brain.encrypt_secret("brain-key")
    telegram_blob = tenant_brain.encrypt_telegram_secret("bot-token")
    assert brain_blob != telegram_blob

    # Rotate the brain domain only. The token must still open.
    monkeypatch.setenv("QAFLOOR_BRAIN_MASTER_KEY", Fernet.generate_key().decode())
    with pytest.raises(tenant_brain.BrainError):
        tenant_brain.decrypt_secret(brain_blob)
    assert tenant_brain.decrypt_telegram_secret(telegram_blob) == "bot-token"

    # Rotate the Telegram domain only. The brain secret must still open.
    monkeypatch.setenv("QAFLOOR_BRAIN_MASTER_KEY", brain_key)
    monkeypatch.setenv("QAFLOOR_TELEGRAM_MASTER_KEY", telegram_key)
    with pytest.raises(tenant_brain.BrainError):
        tenant_brain.decrypt_telegram_secret(telegram_blob)
    assert tenant_brain.decrypt_secret(brain_blob) == "brain-key"



def test_memory_is_answered_in_a_new_session_and_on_telegram(env, attach_fake):
    """A stated fact is remembered for the tenant, not for the session: a
    new session for the same tenant answers from it, and another tenant
    never sees it."""
    port, cookie, tenant = signed_in(env, 0)
    _, beta_cookie, _beta = signed_in(env, 1)
    onboard(port, cookie)
    onboard(port, beta_cookie)
    agent_page = get_page(port, cookie)
    csrf = csrf_from(agent_page)
    save_bot(port, cookie, csrf, token=TOKEN, allowed="111", chat_id="111")

    # Portal: state the fact.
    page = call(port, "GET", "/chat", headers={"Cookie": cookie})[1]
    chat_csrf = csrf_from(page)
    status, payload, _, _ = chat_json(port, cookie, "Our payroll is on the 25th", chat_csrf)
    assert status == 200, payload
    assert "payroll" in json.loads(payload)["reply"].lower()

    # New session for the same tenant: the fact is remembered and answered.
    store = TenantStore(env["tmp"] / "tenants.db")
    try:
        invite = store.invite_user(tenant["tenant_id"], "second@example.com", "viewer")
    finally:
        store.close()
    _, _, cookie2 = accept_invite(port, "second@example.com", invite["token"])
    page2 = call(port, "GET", "/chat", headers={"Cookie": cookie2})[1]
    assert "Payroll day" in page2 and "the 25th" in page2
    status, payload2, _, _ = chat_json(port, cookie2, "When is payroll?", csrf_from(page2))
    reply2 = json.loads(payload2)["reply"]
    assert "25th" in reply2, reply2
    assert json.loads(payload2)["tools"] == []

    # The same fact on the tenant's Telegram bot, asked again from the bot.
    fake = attach_fake
    fake.enqueue(update(701, 111, "Our payroll is on the 25th"))
    post_form(port, cookie, "/agent/telegram/check", csrf)
    assert any("25th" in text for text in fake.sent_texts(TOKEN))
    fake.enqueue(update(702, 111, "When is payroll?"))
    post_form(port, cookie, "/agent/telegram/check", csrf)
    sent = fake.sent_texts(TOKEN)
    assert any("Your payroll is the 25th" in text for text in sent[-2:]), sent[-2:]

    # Another customer never sees the fact, on the page or in an answer.
    beta_page = call(port, "GET", "/chat", headers={"Cookie": beta_cookie})[1]
    assert "Payroll day" not in beta_page
    status, beta_payload, _, _ = chat_json(port, beta_cookie, "When is payroll?",
                                          csrf_from(beta_page))
    beta_reply = json.loads(beta_payload)["reply"]
    assert "25th" not in beta_reply


def test_unanswerable_file_gets_the_refusal_and_what_is_missing(env, attach_fake):
    """A file with no cash data is refused plainly, with what is missing."""
    from preflight_helpers import multipart

    port, cookie, _ = signed_in(env, 0)
    onboard(port, cookie)
    page = call(port, "GET", "/chat", headers={"Cookie": cookie})[1]
    csrf = csrf_from(page)
    body, headers = multipart(
        {"csrf_token": csrf},
        "names.csv",
        "name,note\nAlice,hello\nBob,world\n",
    )
    headers["Cookie"] = cookie
    status, page, _, _ = call(port, "POST", "/files/upload", body,
                             headers=headers, form=False)
    assert status == 200, page[:800]
    match = re.search(r"name=['\"]file_id['\"] value=['\"]([A-Za-z0-9_-]+)['\"]",
                      page)
    assert match, page[:1200]
    file_id = match.group(1)
    status, page, _, _ = post_form(port, cookie, "/files/confirm", csrf,
                                  file_id=file_id)
    assert status == 200, page[:800]

    status, payload, _, _ = chat_json(port, cookie,
                                     "what is our cash balance?", csrf_from(page))
    assert status == 200, payload
    reply = json.loads(payload)["reply"]
    assert reply.startswith("I do not have that"), reply[:400]
    assert "missing" not in reply.lower()
    assert "count rows" in reply.lower() or "a column named" in reply.lower()
    assert json.loads(payload)["refused"] is True
    assert json.loads(payload)["missing"]



def test_day_six_warning_and_pay_continues_the_same_team_memory_and_end_date(
        env, attach_fake):
    """Day 6 warns, and continuing keeps the team, the memory and the end date."""
    port, cookie, tenant = signed_in(env, 0)
    tenant_id = tenant["tenant_id"]

    # An owner can start and continue a hire; the signed-in viewer cannot.
    store = TenantStore(env["tmp"] / "tenants.db")
    owner_invite = store.invite_user(tenant_id, "owner@example.com", "owner")
    _, _, owner_cookie = accept_invite(port, "owner@example.com",
                                      owner_invite["token"])
    status, _, _, _ = call(
        port, "POST", "/hire",
        {"action": "start", "days": "7"},
        headers={"Cookie": owner_cookie}, form=True,
    )
    assert status == 302, status
    onboard(port, owner_cookie)

    # State the memory before the hire moves.
    page = call(port, "GET", "/chat", headers={"Cookie": owner_cookie})[1]
    csrf = csrf_from(page)
    status, payload, _, _ = chat_json(port, owner_cookie,
                                     "Our payroll is on the 25th", csrf)
    assert status == 200, payload
    assert "25th" in json.loads(payload)["reply"]

    # Move the hire to its last day (day 6 of 7).
    now = time.time()
    with sqlite3.connect(env["tmp"] / "tenants.db") as conn:
        conn.execute("UPDATE hires SET expires_at = ? WHERE tenant_id = ?",
                     (now + 86400, tenant_id))
        conn.execute("UPDATE tenants SET expires_at = ? WHERE id = ?",
                     (now + 86400, tenant_id))

    page = call(port, "GET", "/hire", headers={"Cookie": owner_cookie})[1]
    text = page
    assert "Your hire is ending" in text
    assert "day 6 of 7" in text

    # Pay: continue the hire by seven days. Capture the same hire first.
    before = store.hire_status(tenant_id)
    status, _, _, _ = call(
        port, "POST", "/hire",
        {"action": "renew", "days": "7"},
        headers={"Cookie": owner_cookie}, form=True,
    )
    assert status == 302, status

    page = call(port, "GET", "/hire", headers={"Cookie": owner_cookie})[1]
    text = page
    assert "14 days" in text
    assert "Days left" in text

    # The same hire, extended: same start, same team, end date moved by seven
    # days, and the memory still in the thread.
    after = store.hire_status(tenant_id)
    assert after["started_at"] == before["started_at"]
    assert after["hire_days"] == before["hire_days"] + 7
    assert after["expires_at_epoch"] == before["expires_at_epoch"] + 7 * 86400
    from cashflow import qa_chat
    record = qa_chat.load_conversation(f"tenant-{tenant_id}")
    assert record is not None
    assert record["memory"]["facts"]["payroll_day"] == "the 25th"
    invite = store.invite_user(tenant_id, "again@example.com", "viewer")
    store.close()
    _, _, cookie2 = accept_invite(port, "again@example.com", invite["token"])
    page2 = call(port, "GET", "/chat", headers={"Cookie": cookie2})[1]
    assert "Payroll day" in page2 and "the 25th" in page2
    status, payload2, _, _ = chat_json(port, cookie2, "When is payroll?",
                                      csrf_from(page2))
    reply2 = json.loads(payload2)["reply"]
    assert "25th" in reply2, reply2
    assert json.loads(payload2)["tools"] == []
