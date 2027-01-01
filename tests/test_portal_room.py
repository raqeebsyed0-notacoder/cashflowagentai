"""Portal approval room tests. Item 1 only, sample data, simulated sending."""
from __future__ import annotations

import http.client
import json
import re
import threading
from pathlib import Path
from urllib.parse import urlencode

import pytest

from cashflow import demo_case, mcp_server
from cashflow.audit import AuditTrail
from cashflow.web import app as web_app


@pytest.fixture()
def room(tmp_path, monkeypatch, healthy_storage):
    state = tmp_path / "mcp_state.json"
    audit = tmp_path / "audit.jsonl"
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(state))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(audit))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(healthy_storage["db"]))
    monkeypatch.setattr(web_app, "CASHFLOW_DIRECTOR_TOKEN", "test-director-token")
    session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler.session = session
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield {"port": server.server_address[1], "state": state, "audit": audit,
           "session": session}
    server.shutdown()
    server.server_close()


def call(room, method, path, body=None, cookie=None):
    conn = http.client.HTTPConnection("127.0.0.1", room["port"], timeout=10)
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if cookie:
        headers["Cookie"] = cookie
    conn.request(method, path, body=urlencode(body or {}), headers=headers)
    resp = conn.getresponse()
    text = resp.read().decode("utf-8")
    out = (resp.status, text, resp.getheader("Set-Cookie") or "")
    conn.close()
    return out


def login_csrf(room):
    """GET /login and return (token, the visitor cookie it was issued to)."""
    status, body, set_cookie = call(room, "GET", "/login")
    assert status == 200, body
    match = re.search(r'name="csrf_token" value="([0-9a-f]+)"', body)
    assert match, body
    visitor = set_cookie.split(";", 1)[0]
    assert visitor.startswith("qafloor_visit="), f"no pre-session cookie: {set_cookie!r}"
    return match.group(1), visitor


def login(room):
    token, visitor = login_csrf(room)
    status, _, set_cookie = call(room, "POST", "/login",
                                 {"director_token": "test-director-token",
                                  "csrf_token": token}, cookie=visitor)
    assert status == 302
    return set_cookie.split(";")[0]


def csrf(room, cookie):
    status, body, _ = call(room, "GET", "/room", cookie=cookie)
    assert status == 200, body
    match = re.search(r'name="csrf_token" value="([0-9a-f]+)"', body)
    assert match, body
    return match.group(1), body


def prepare():
    pack = mcp_server.prepare_pack("confirm_payment_date")
    assert pack["ok"], pack
    return pack


def test_health_ok_no_data(room):
    status, body, _ = call(room, "GET", "/health")
    assert status == 200
    assert body.strip() == "ok"


def test_room_unauthenticated_refused(room):
    status, _, _ = call(room, "GET", "/room")
    assert status == 401
    status, _, _ = call(room, "POST", "/room/approve", {"pack_id": "x"})
    assert status == 401


def test_room_no_pack_says_so_plainly(room):
    cookie = login(room)
    _, body = csrf(room, cookie)
    assert "Sample data, simulated sending" in body
    assert "No pack prepared yet" in body
    assert "prepare_pack" in body


def test_room_shows_pack_exact_figures(room):
    pack = prepare()
    cookie = login(room)
    _, body = csrf(room, cookie)
    assert pack["pack_id"] in body
    assert pack["content_hash"] in body
    assert "AED 14,000.00" in body
    assert "2027-03-05" in body
    assert "AED -82,000.00" in body
    assert "2027-02-15" in body
    assert "early warning only" in body
    assert "Sample data, simulated sending" in body
    assert "No money has moved" in body
    assert demo_case.START_DATE.isoformat() in body


def test_csrf_refusal(room):
    pack = prepare()
    cookie = login(room)
    status, _, _ = call(room, "POST", "/room/approve",
                        {"pack_id": pack["pack_id"], "csrf_token": "wrong"},
                        cookie=cookie)
    assert status == 403
    state = json.loads(room["state"].read_text())
    assert state["approvals"] == {}


def test_approve_then_simulated_send_once_second_refused(room):
    pack = prepare()
    cookie = login(room)
    token, _ = csrf(room, cookie)
    status, body, _ = call(room, "POST", "/room/approve",
                           {"pack_id": pack["pack_id"], "csrf_token": token},
                           cookie=cookie)
    assert status == 200, body
    assert "Approved" in body
    token, _ = csrf(room, cookie)
    status, body, _ = call(room, "POST", "/room/send",
                           {"pack_id": pack["pack_id"], "csrf_token": token},
                           cookie=cookie)
    assert status == 200, body
    assert "Simulated send receipt" in body
    assert "No money has moved" in body
    assert "AED 14,000.00" in body  # forecast rerun, unchanged
    token, _ = csrf(room, cookie)
    status, body, _ = call(room, "POST", "/room/send",
                           {"pack_id": pack["pack_id"], "csrf_token": token},
                           cookie=cookie)
    assert status == 409
    assert "already sent" in body.lower()
    assert AuditTrail(room["audit"]).verify()


def test_send_without_approval_refused(room):
    pack = prepare()
    cookie = login(room)
    token, _ = csrf(room, cookie)
    status, body, _ = call(room, "POST", "/room/send",
                           {"pack_id": pack["pack_id"], "csrf_token": token},
                           cookie=cookie)
    assert status == 409
    assert "approval" in body.lower()


def test_reject_executes_nothing(room):
    pack = prepare()
    cookie = login(room)
    token, _ = csrf(room, cookie)
    status, body, _ = call(room, "POST", "/room/reject",
                           {"pack_id": pack["pack_id"], "csrf_token": token},
                           cookie=cookie)
    assert status == 200, body
    assert "Rejected" in body
    state = json.loads(room["state"].read_text())
    assert state["sends"] == {}
    assert state["approvals"] == {}
    token, _ = csrf(room, cookie)
    status, _, _ = call(room, "POST", "/room/send",
                        {"pack_id": pack["pack_id"], "csrf_token": token},
                        cookie=cookie)
    assert status == 409


def test_tampered_pack_refused(room):
    pack = prepare()
    cookie = login(room)
    token, _ = csrf(room, cookie)
    call(room, "POST", "/room/approve",
         {"pack_id": pack["pack_id"], "csrf_token": token}, cookie=cookie)
    state = json.loads(room["state"].read_text())
    state["packs"][pack["pack_id"]]["draft"] = "tampered"
    room["state"].write_text(json.dumps(state))
    token, _ = csrf(room, cookie)
    status, body, _ = call(room, "POST", "/room/send",
                           {"pack_id": pack["pack_id"], "csrf_token": token},
                           cookie=cookie)
    assert status == 409
    assert "changed after approval" in body


def test_reset_clears_state(room):
    prepare()
    cookie = login(room)
    token, _ = csrf(room, cookie)
    status, body, _ = call(room, "POST", "/room/reset",
                           {"csrf_token": token}, cookie=cookie)
    assert status == 200, body
    assert "No pack prepared yet" in body
    state = json.loads(room["state"].read_text())
    assert state["packs"] == {} and state["approvals"] == {} and state["sends"] == {}


def test_login_redirects_to_room(room):
    conn = http.client.HTTPConnection("127.0.0.1", room["port"], timeout=10)
    status, body, set_cookie = call(room, "GET", "/login")
    assert status == 200, body
    match = re.search(r'name="csrf_token" value="([0-9a-f]+)"', body)
    assert match, body
    visitor = set_cookie.split(";", 1)[0]
    assert visitor.startswith("qafloor_visit="), f"no pre-session cookie: {set_cookie!r}"
    conn.request("POST", "/login",
                 body=urlencode({"director_token": "test-director-token",
                                 "csrf_token": match.group(1)}),
                 headers={"Content-Type": "application/x-www-form-urlencoded",
                          "Cookie": visitor})
    resp = conn.getresponse()
    resp.read()
    assert resp.status == 302
    assert resp.getheader("Location") == "/room"
    conn.close()


def test_session_key_selects_different_state_file(room):
    from cashflow.web import room as portal_room

    default = mcp_server.resolve_state_path()
    assert default == room["state"]
    assert portal_room.resolve_state_path() == default
    a = portal_room.resolve_state_path("judge-a")
    b = portal_room.resolve_state_path("judge-b")
    assert a != b and a != default and b != default
    assert a.parent == default.parent
    # load/save route through the same resolution point
    mcp_server.save_state(
        {"packs": {"p1": {}}, "approvals": {}, "sends": {}, "rejections": {}},
        session_key="judge-a",
    )
    assert a.exists() and not b.exists()
    assert "p1" in mcp_server.load_state(session_key="judge-a")["packs"]
    assert mcp_server.load_state(session_key="judge-b")["packs"] == {}
    assert mcp_server.load_state()["packs"] == {}


def test_packs_in_one_session_invisible_in_another(room):
    from cashflow.web import room as portal_room

    pack = prepare()  # default session
    state = mcp_server.load_state()
    mcp_server.save_state(state, session_key="judge-a")

    body_a = portal_room.room_body("csrf", session_key="judge-a")
    assert pack["pack_id"] in body_a
    body_b = portal_room.room_body("csrf", session_key="judge-b")
    assert pack["pack_id"] not in body_b
    assert "No pack prepared yet" in body_b

    ok, _ = portal_room.approve_pack(pack["pack_id"], session_key="judge-b")
    assert not ok
    portal_room.reset_sample(session_key="judge-b")
    assert pack["pack_id"] in mcp_server.load_state(session_key="judge-a")["packs"]
    ok, _ = portal_room.approve_pack(pack["pack_id"], session_key="judge-a")
    assert ok
    ok, _ = portal_room.send_pack(pack["pack_id"], session_key="judge-a")
    assert ok
    ok, _ = portal_room.send_pack(pack["pack_id"], session_key="judge-a")
    assert not ok


def test_demo_public_read_only_no_actions(room):
    pack = prepare()
    status, body, set_cookie = call(room, "GET", "/demo")
    assert status == 200, body
    # The sample page carries the real Qafloor figures, not the weather shell.
    for forbidden in ("Weather Forecast", "Calfin", "Strom", "Jakarta", 'href="#"'):
        assert forbidden not in body, forbidden
    assert "Qafloor demo" in body
    assert "Know when cash hits the floor" in body
    assert "AED 145,000.00" in body
    assert "AED -82,000.00" in body
    assert "Prepared, waiting for director" in body
    # No forms, no session, no action endpoints, and the pack state is untouched.
    assert "<form" not in body
    assert "csrf_token" not in body
    for action in ("/room/approve", "/room/reject", "/room/send", "/room/reset"):
        assert action not in body
    assert set_cookie == ""
    # No POST surface on the demo route.
    status, _, _ = call(room, "POST", "/demo", {"pack_id": pack["pack_id"]})
    assert status == 404
    state = json.loads(room["state"].read_text())
    assert state["approvals"] == {} and state["sends"] == {}


def test_demo_without_pack_still_shows_sample(room):
    status, body, _ = call(room, "GET", "/demo")
    assert status == 200, body
    assert "Qafloor demo" in body
    assert "SAMPLE READ ONLY. No login." in body
    assert "No pack prepared yet" in body
    assert "<form" not in body


def test_login_links_to_demo(room):
    status, body, _ = call(room, "GET", "/login")
    assert status == 200, body
    assert 'href="/demo"' in body
    assert "Open sample demo, no login" in body


def test_demo_never_shows_tenant_pack(room):
    pack = prepare()  # default sample session
    state = mcp_server.load_state()
    mcp_server.save_state(state, session_key="tenant-secret")
    mcp_server.save_state(
        {"packs": {}, "approvals": {}, "sends": {}, "rejections": {}})
    status, body, _ = call(room, "GET", "/demo",
                           cookie="tenant_session=whatever; tenant_id=secret")
    assert status == 200, body
    assert "Qafloor demo" in body
    assert "SAMPLE READ ONLY. No login." in body
    assert "No pack prepared yet" in body
    assert pack["pack_id"] not in body
    # A tenant cookie cannot change the public sample body.
    anon_status, anon_body, _ = call(room, "GET", "/demo")
    assert anon_status == 200
    assert body == anon_body
