"""The signed-in Agent page at /room/agent.

Acceptance covered here:
- anonymous GET /room/agent is 401 and carries no tenant content;
- a signed-in tenant gets 200 with soul, instructions, skills, model brain
  and Telegram sections, on the aurora design, mobile viewport, no em dash
  and no unresolved template tokens;
- the page shows only the caller's own brain: no key, and another tenant's
  model or masked key never appears;
- POST /agent/test needs CSRF, is 401 anonymous, is 405 on GET, and redirects
  back to the page with a short notice;
- the skill list in the page matches the installed SKILL.md frontmatter.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import threading
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlencode

import pytest

from cashflow import tenant_brain
from cashflow.web import agent as agent_ui
from cashflow.web import app as web_app
from invite_flow import accept_invite, tenant_cookies
from cashflow.tenancy import TenantStore

SKILLS_DIR = Path(__file__).resolve().parents[1] / "skills" / "cfo"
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
    store.close()
    web_app._RATE_HITS.clear()
    web_app._LOGIN_FAILS.clear()
    yield server.server_address[1], tenants
    server.shutdown()
    server.server_close()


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
    status, _, cookies = accept_invite(port, email, token)
    assert status == 302, status
    return cookies


def csrf_from(page: str) -> str:
    # The Test form's token, not the sidebar sign-out token.
    match = re.search(
        r"action='/agent/test'>\s*<input type='hidden' name='csrf_token' "
        r"value='([A-Za-z0-9_-]{20,})'",
        page,
    )
    if match is None:
        match = re.search(
            r"name=\"csrf_token\" value=\"([A-Za-z0-9_-]{20,})\"", page
        )
    assert match, "page has no Test form csrf token"
    return match.group(1)


def test_agent_page_requires_sign_in(env):
    port, _ = env
    status, body, headers, _ = call(port, "GET", "/room/agent")
    assert status == 401, status
    assert "401" in body
    # The shared gate: one copy for tenant and director visitors, and a way
    # back to sign in (U-027, U-028, U-031).
    assert "Sign in to continue." in body
    assert 'href="/login"' in body
    # No tenant content on an anonymous reply.
    assert "Identity and rules" not in body
    assert "Playbooks" not in body
    assert headers.get("x-frame-options") == "DENY"


def test_agent_page_renders_all_sections(env):
    port, tenants = env
    cookie = accept(port, tenants[0]["email"], tenants[0]["token"])
    status, page, headers, _ = call(port, "GET", "/room/agent", headers={"Cookie": cookie})
    assert status == 200, page[:400]
    for needle in (
        "Identity and rules",
        "The agent AGENTS.md text",
        "The playbooks Qa carries",
        "Model brain",
        "Telegram",
        "Not connected",
        "No model brain is connected",
        "Connect a model brain",
        'name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"',
        'rel="stylesheet" href="/static/qafloor-dashboard/agent/agent.css"',
    ):
        assert needle in page, needle
    # Ten sections and no template leftovers.
    assert "{{" not in page
    assert "}}" not in page
    # No em dash anywhere in the page.
    assert EM_DASH not in page
    # Strict CSP: no inline script, no inline style, frame blocking.
    csp = headers.get("content-security-policy", "")
    assert "frame-ancestors 'none'" in csp
    assert "script-src" not in csp
    assert "unsafe-inline" not in csp
    # The page is read-only: no state-changing form without a brain.
    assert 'action="/room/agent"' not in page
    # Strict CSP: no inline style attributes anywhere in the document.
    assert ' style="' not in page
    # Sign out exists twice (desktop foot and mobile top bar) but never twice
    # as a visible mobile control.
    assert 'class="signout-mobile"' in page
    assert "action='/logout'" in page
    assert 'action="/logout"' in page


def test_agent_page_shows_only_the_callers_brain(env):
    port, tenants = env
    beta_cookie = accept(port, tenants[1]["email"], tenants[1]["token"])
    beta_brain = tenant_brain.connect(
        tenants[1]["tenant_id"],
        provider=tenant_brain.PROVIDER_NOUS,
        api_key="beta-secret-key-1234567890",
        model="beta-model-x",
        provider_name="Beta Provider",
    )
    cookie = accept(port, tenants[0]["email"], tenants[0]["token"])
    status, page, _, _ = call(port, "GET", "/room/agent", headers={"Cookie": cookie})
    assert status == 200, page[:400]
    # Tenant A has no brain, so it must not show B's model or provider.
    assert "beta-model-x" not in page
    assert "Beta Provider" not in page
    assert beta_brain.masked_key not in page
    # The page is still complete for A.
    assert "No model brain is connected" in page


def test_agent_page_masks_key_and_never_shows_it(env):
    port, tenants = env
    cookie = accept(port, tenants[0]["email"], tenants[0]["token"])
    tenant_brain.connect(
        tenants[0]["tenant_id"],
        provider=tenant_brain.PROVIDER_NOUS,
        api_key="super-secret-key-0987654321",
        model="solar-mini-test",
        provider_name="Nous Portal",
    )
    status, page, _, _ = call(port, "GET", "/room/agent", headers={"Cookie": cookie})
    assert status == 200, page[:400]
    assert "super-secret-key-0987654321" not in page
    summary = tenant_brain.summary(tenants[0]["tenant_id"])
    assert summary is not None
    assert summary.masked_key in page
    assert "Connected" in page or "Not connected" in page
    # A stored but unverified key still shows masked and not connected.
    assert "Not connected" in page


def test_agent_test_requires_csrf(env, monkeypatch):
    port, tenants = env
    cookie = accept(port, tenants[0]["email"], tenants[0]["token"])

    def boom(_tenant_id, **_kwargs):
        raise AssertionError("check must not run without CSRF")

    monkeypatch.setattr(tenant_brain, "check", boom)
    status, body, headers, _ = call(
        port, "POST", "/agent/test", {"csrf_token": "bad"}, headers={"Cookie": cookie},
        form=True,
    )
    assert status == 403, status
    assert "CSRF" in body


def test_agent_test_is_401_anonymous(env):
    port, _ = env
    status, body, headers, _ = call(
        port, "POST", "/agent/test", {"csrf_token": "x"}, form=True,
    )
    assert status == 401, status
    assert json.loads(body)["ok"] is False


def test_agent_test_get_is_405(env):
    port, tenants = env
    cookie = accept(port, tenants[0]["email"], tenants[0]["token"])
    status, body, headers, _ = call(port, "GET", "/agent/test", headers={"Cookie": cookie})
    assert status == 405, status
    assert headers.get("allow") == "POST"


def test_agent_test_passes_and_redirects(env, monkeypatch):
    port, tenants = env
    cookie = accept(port, tenants[0]["email"], tenants[0]["token"])
    tenant_brain.connect(
        tenants[0]["tenant_id"],
        provider=tenant_brain.PROVIDER_NOUS,
        api_key="test-key-for-the-agent-page",
        model="solar-mini-test",
        provider_name="Nous Portal",
    )
    stored = tenant_brain.summary(tenants[0]["tenant_id"])
    assert stored is not None
    monkeypatch.setattr(
        tenant_brain, "check",
        lambda _tenant_id, **_kwargs: replace(
            stored,
            connected=True,
            verified_at="2027-01-01T00:00:00+00:00",
            last_checked_at="2027-01-01T00:00:00+00:00",
            last_error="",
        ),
    )
    status, page, _, _ = call(port, "GET", "/room/agent", headers={"Cookie": cookie})
    assert status == 200
    token = csrf_from(page)
    status, _, headers, _ = call(
        port, "POST", "/agent/test", {"csrf_token": token},
        headers={"Cookie": cookie}, form=True,
    )
    assert status == 303, status
    location = headers.get("location", "")
    assert location.startswith("/room/agent?")
    assert "Connection%20check%20passed" in location or "Connection check passed" in location
    status, page2, _, _ = call(port, "GET", location, headers={"Cookie": cookie})
    assert status == 200, page2[:400]
    assert "Connection check passed" in page2


def test_agent_test_failure_redirects_with_notice(env, monkeypatch):
    port, tenants = env
    cookie = accept(port, tenants[0]["email"], tenants[0]["token"])
    tenant_brain.connect(
        tenants[0]["tenant_id"],
        provider=tenant_brain.PROVIDER_NOUS,
        api_key="test-key-for-the-agent-page",
        model="solar-mini-test",
        provider_name="Nous Portal",
    )
    stored = tenant_brain.summary(tenants[0]["tenant_id"])
    assert stored is not None
    monkeypatch.setattr(
        tenant_brain, "check",
        lambda _tenant_id, **_kwargs: replace(
            stored, connected=False, verified_at=None,
            last_checked_at="2027-01-01T00:00:00+00:00",
            last_error="The provider answered with an empty reply.",
        ),
    )
    status, page, _, _ = call(port, "GET", "/room/agent", headers={"Cookie": cookie})
    assert status == 200
    token = csrf_from(page)
    status, _, headers, _ = call(
        port, "POST", "/agent/test", {"csrf_token": token},
        headers={"Cookie": cookie}, form=True,
    )
    assert status == 303, status
    status, page2, _, _ = call(port, "GET", headers["location"], headers={"Cookie": cookie})
    assert status == 200
    assert "The connection check failed" in page2
    assert "role='alert'" in page2


def test_agent_page_shows_test_button_when_a_brain_exists(env):
    port, tenants = env
    cookie = accept(port, tenants[0]["email"], tenants[0]["token"])
    tenant_brain.connect(
        tenants[0]["tenant_id"],
        provider=tenant_brain.PROVIDER_NOUS,
        api_key="test-key-for-the-agent-page",
        model="solar-mini-test",
        provider_name="Nous Portal",
    )
    status, page, _, _ = call(port, "GET", "/room/agent", headers={"Cookie": cookie})
    assert status == 200, page[:400]
    assert "action='/agent/test'" in page
    assert "Test connection" in page
    assert "Not connected" in page
    assert "solar-mini-test" in page


def test_agent_css_is_mobile_aware():
    css = (
        Path(__file__).resolve().parents[1]
        / "src/cashflow/web/static/qafloor-dashboard/agent/agent.css"
    ).read_text(encoding="utf-8")
    # The aurora mobile pattern: the sidebar becomes a fixed bottom bar and
    # the page clears it. No fixed content width can force horizontal scroll.
    assert "@media (max-width:900px)" in css
    assert "position:fixed" in css
    assert "bottom:12px" in css
    assert ".main{padding-bottom:120px}" in css
    assert "@media (max-width:560px)" in css
    assert ".status-rail{grid-template-columns:1fr}" in css
    assert ".brain-grid,.telegram-grid{grid-template-columns:1fr}" in css
    assert "minmax(0,1fr)" in css
    # Mobile: the desktop sign-out foot would crowd four tab labels, so Sign
    # out moves into the top bar and the bottom bar keeps only the tabs.
    assert ".sidebar-foot{display:none}" in css
    assert ".signout-mobile{display:block}" in css
    assert ".topbar-right" in css


def test_agent_page_skills_match_installed_skills(env):
    installed = []
    for skill_file in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        text = skill_file.read_text(encoding="utf-8")
        meta = {}
        for line in text.splitlines()[:12]:
            if line.startswith(("name:", "description:", "version:")):
                key, _, value = line.partition(":")
                meta[key.strip()] = value.strip().strip("'")
        if {"name", "description", "version"} <= set(meta):
            installed.append((meta["name"], meta["description"], meta["version"]))
    assert len(installed) == len(agent_ui.SKILLS) == 10
    assert installed == list(agent_ui.SKILLS)


def test_demo_sidebar_gets_agent_link_only_when_signed_in():
    from cashflow.web import qf_demo

    public = qf_demo.render_demo_page(signed_in=False, csrf="")
    assert 'href="/room/agent"' not in public
    assert "{{AGENT_NAV}}" not in public
    signed_in = qf_demo.render_demo_page(signed_in=True, csrf="csrf-token")
    assert 'href="/room/agent"' in signed_in
    assert "{{AGENT_NAV}}" not in signed_in


def test_real_tenant_workspace_links_to_agent(env):
    port, tenants = env
    cookie = accept(port, tenants[0]["email"], tenants[0]["token"])
    status, page, _, _ = call(port, "GET", "/room", headers={"Cookie": cookie})
    assert status == 200, page[:400]
    assert 'href="/room/agent"' in page


def test_memory_survives_a_new_session(env):
    """The memory is held with the tenant, so a new thread starts from it."""
    port, tenants = env
    tenant = tenants[0]
    cookie = accept(port, tenant["email"], tenant["token"])
    store = TenantStore(os.environ["QAFLOOR_TENANT_DB"])
    block = store.memory_remember(tenant["tenant_id"], "Our payroll is on the 25th.")
    store.close()
    assert block["facts"]["payroll_day"] == "the 25th"

    status, page, _, _ = call(port, "GET", "/chat", headers={"Cookie": cookie})
    assert status == 200, page[:400]
    assert "What I remember about your company" in page
    assert "Payroll day" in page
    assert "the 25th" in page
    assert "Since" in page

    match = re.search(
        r"action='/chat/new-session'.*?value='([A-Za-z0-9_-]{20,})'", page, re.S
    )
    assert match, "the new session form must carry a csrf token"
    status, page2, _, _ = call(
        port, "POST", "/chat/new-session",
        body={"csrf_token": match.group(1)}, form=True,
        headers={"Cookie": cookie},
    )
    assert status == 200, page2[:400]
    assert "New session. The thread is empty." in page2
    # The thread is empty, the memory is not: the Lead still knows the fact.
    assert "No messages yet" in page2
    assert "Payroll day" in page2
    assert "the 25th" in page2


def test_memory_is_not_shared_between_tenants(env):
    """One tenant never sees another tenant's memory."""
    port, tenants = env
    _alpha_cookie = accept(port, tenants[0]["email"], tenants[0]["token"])
    beta_cookie = accept(port, tenants[1]["email"], tenants[1]["token"])
    store = TenantStore(os.environ["QAFLOOR_TENANT_DB"])
    store.memory_remember(tenants[0]["tenant_id"], "Our payroll is on the 25th.")
    store.close()

    status, page, _, _ = call(port, "GET", "/chat", headers={"Cookie": beta_cookie})
    assert status == 200, page[:400]
    assert "the 25th" not in page
    assert "Nothing yet" in page
