"""P4: the six fleet reference checks shown beside every Qa answer, figures from code.

What these tests hold down:
  * a reply carries all six lanes, in fleet order, each with a figure and a
    one-line finding;
  * every figure is a leaf of ``verification.recompute`` for that area, with no
    model and no page arithmetic;
  * a lane that fails to recompute is stopped: empty figure, no number from it
    in the reply or the page, and the reply says so plainly;
  * the checks survive a restart because they are stored with the thread.

Isolation: each test gets its own state files under tmp_path and a fresh server,
like the P1 chat tests. The audit trail follows the suite-wide fixture.
"""

from __future__ import annotations

import http.client
import json
import re
import threading
from urllib.parse import urlencode

import pytest

from cashflow import qa_chat, verification
from cashflow.tenancy import TenantStore
from cashflow.web import app as web_app
from preflight_helpers import onboard

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
_ACCEPTED: dict[tuple[int, str], str] = {}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(tmp_path / "tenants.db"))
    monkeypatch.setenv("QAFLOOR_OUTBOX_FILE", str(tmp_path / "outbox.jsonl"))
    monkeypatch.delenv("NOUS_PORTAL_API_KEY", raising=False)
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    web_app._RATE_HITS.clear()
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    store = TenantStore(tmp_path / "tenants.db")
    tenant = store.create_tenant("alpha", ttl_days=30)
    invite = store.invite_user(tenant["id"], "alpha@example.com", "viewer")
    tenant["email"] = "alpha@example.com"
    tenant["token"] = invite["token"]
    store.close()
    # Bring the tenant to the minimum set so these tests exercise answers,
    # not the pre-flight gate (which has its own tests).
    port = server.server_address[1]
    client = Client(port)
    client.accept(tenant["email"], tenant["token"])
    onboard(client)
    _ACCEPTED[(port, tenant["email"])] = client.cookie
    yield port, tenant, tmp_path
    server.shutdown()
    server.server_close()


class Client:
    """One cookie jar, one connection per request, like the P1 chat tests."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.cookie = ""

    def request(self, method: str, path: str, body: bytes | None = None,
                headers: dict[str, str] | None = None) -> tuple[int, str, dict[str, str]]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            merged = {"Cookie": self.cookie} if self.cookie else {}
            merged.update(headers or {})
            conn.request(method, path, body=body, headers=merged)
            response = conn.getresponse()
            return (response.status, response.read().decode("utf-8", errors="replace"),
                    {key.lower(): value for key, value in response.getheaders()})
        finally:
            conn.close()

    def form(self, path: str, fields: dict[str, str]) -> tuple[int, str, dict[str, str]]:
        return self.request("POST", path, urlencode(fields).encode("ascii"),
                           {"Content-Type": "application/x-www-form-urlencoded"})

    def json(self, path: str, payload: dict) -> tuple[int, dict, dict[str, str]]:
        status, text, headers = self.request(
            "POST", path, json.dumps(payload).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = {"raw": text}
        return status, data, headers

    def get(self, path: str) -> tuple[int, str, dict[str, str]]:
        return self.request("GET", path)

    def accept(self, email: str, token: str) -> None:
        cached = _ACCEPTED.get((self.port, email))
        if cached:
            self.cookie = cached
            return
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("POST", "/invite/accept",
                         body=urlencode({"email": email, "token": token}).encode("ascii"),
                         headers={"Content-Type": "application/x-www-form-urlencoded"})
            response = conn.getresponse()
            response.read()
            values = [value for key, value in response.getheaders()
                      if key.lower() == "set-cookie"]
            assert response.status == 302, f"invite accept failed: {response.status}"
        finally:
            conn.close()
        self.cookie = "; ".join(
            value.split(";")[0] for value in values
            if value.startswith(("qafloor_tenant_session=", "qafloor_tenant_id="))
        )

    def csrf(self, path: str = "/chat") -> str:
        status, page, _ = self.get(path)
        assert status == 200, f"GET {path} returned {status}"
        match = CSRF_RE.search(page)
        assert match, "the chat page carries no csrf_token input"
        return match.group(1)


# The leaf of each area's recomputation that the panel must show.
FIGURE_PATHS = {
    "cash_position": ("net_position",),
    "receivables": ("total",),
    "payables": ("lines", -1, "cumulative_amount"),
    "margin": ("operating_margin_pct",),
    "risk": ("max_severity",),
    "forecast": ("expected", "minimum_cash"),
}


def leaf(report: dict, path: tuple) -> str:
    value: object = report
    for key in path:
        value = value[key]
    return str(value)


def expected_figure(area: str) -> str:
    return leaf(verification.recompute(area), FIGURE_PATHS[area])


def ask(client: Client, csrf_token: str, question: str) -> dict:
    status, data, _ = client.json("/chat", {"message": question, "csrf_token": csrf_token})
    assert status == 200, data
    assert data["ok"] is True
    return data


def test_reply_carries_all_six_checks_from_recompute(env):
    _, tenant, _ = env
    client = Client(env[0])
    client.accept(tenant["email"], tenant["token"])
    data = ask(client, client.csrf(), "what is the lowest balance and when does cash go negative?")

    checks = data["checks"]
    assert checks is not None
    assert checks["all_ok"] is True
    assert checks["stopped"] == []
    assert [item["area"] for item in checks["checks"]] == list(verification.AREAS)
    assert len(checks["checks"]) == 6

    for item in checks["checks"]:
        assert item["status"] == "ok"
        assert item["label"]
        assert item["figure"] == expected_figure(item["area"]), item["area"]
        assert item["finding"] and item["finding"].strip()
        assert item["figure"] not in ("", "—")

    # The sample is labelled. The page carries the no-approval rule.
    assert checks["sample_label"].startswith("SAMPLE")
    status, page, _ = client.get("/chat")
    assert status == 200
    assert "Qa cannot approve, reject or send" in page


def test_reply_says_the_checks_run_on_the_fleet_sample(env):
    """The reply never claims the lanes are computed from the chat answer.

    Gap 4: the six lanes run on the fleet sample, so the copy names that and
    says they are not computed from the tenant's own data.
    """
    _, tenant, _ = env
    client = Client(env[0])
    client.accept(tenant["email"], tenant["token"])
    data = ask(client, client.csrf(), "what is the lowest balance?")

    reply = data["reply"].lower()
    assert "fleet sample" in reply
    assert "not on your data" in reply
    assert "behind this answer" not in reply
    assert data["checks"]["sample_label"].startswith("SAMPLE")


def test_chat_page_shows_all_six_checks_with_the_same_figures(env):
    _, tenant, _ = env
    client = Client(env[0])
    client.accept(tenant["email"], tenant["token"])
    ask(client, client.csrf(), "what actions are available inside the director cap?")

    status, page, _ = client.get("/chat")
    assert status == 200
    assert "Fleet reference checks (separate sample)" in page
    assert "run on that sample, not on the chat case" in page
    assert "Fleet analysis sample" in page or "Sample:" in page
    labels = {
        "cash_position": "Cash position",
        "receivables": "Receivables",
        "payables": "Payables",
        "margin": "Margin",
        "risk": "Risk",
        "forecast": "Forecast",
    }
    for area in verification.AREAS:
        report = verification.recompute(area)
        figure = leaf(report, FIGURE_PATHS[area])
        assert labels[area] in page
        assert figure in page, f"{area} figure {figure} not on the page"
    assert "STOPPED" not in page


def test_failed_recompute_stops_that_lane(env, monkeypatch):
    _, tenant, _ = env
    stopped_figure = leaf(verification.recompute("payables"), FIGURE_PATHS["payables"])
    real = verification.recompute

    def boom(area, dataset=None):
        if area == "payables":
            raise RuntimeError("injected recompute failure")
        return real(area, dataset)

    monkeypatch.setattr(verification, "recompute", boom)

    client = Client(env[0])
    client.accept(tenant["email"], tenant["token"])
    data = ask(client, client.csrf(), "what is the lowest balance and when does cash go negative?")

    checks = data["checks"]
    assert checks["all_ok"] is False
    assert checks["stopped"] == ["payables"]

    rows = {item["area"]: item for item in checks["checks"]}
    assert rows["payables"]["status"] == "stopped"
    assert rows["payables"]["figure"] == ""
    assert rows["payables"]["finding"]
    for area in verification.AREAS:
        if area != "payables":
            assert rows[area]["status"] == "ok"
            assert rows[area]["figure"] == expected_figure(area)

    reply = data["reply"].lower()
    assert "stopped the payables lane" in reply
    assert "no figure from that lane is shown" in reply
    # No number from the stopped lane appears in the reply text.
    assert stopped_figure not in data["reply"]

    status, page, _ = client.get("/chat")
    assert status == 200
    assert "Fleet reference checks (separate sample)" in page
    assert "STOPPED" in page
    assert stopped_figure not in page
    # The lanes that still stand are shown.
    for area in ("cash_position", "receivables", "margin", "risk", "forecast"):
        assert leaf(verification.recompute(area), FIGURE_PATHS[area]) in page


def test_checks_survive_a_restart(env):
    _, tenant, tmp = env
    client = Client(env[0])
    client.accept(tenant["email"], tenant["token"])
    data = ask(client, client.csrf(), "what is the lowest balance?")
    figures = {item["area"]: item["figure"] for item in data["checks"]["checks"]}

    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        restarted = Client(server.server_address[1])
        restarted.cookie = client.cookie
        status, page, _ = restarted.get("/chat")
        assert status == 200
        for area, figure in figures.items():
            assert figure in page, f"{area} figure {figure} lost across restart"
        assert "Fleet reference checks (separate sample)" in page
    finally:
        server.shutdown()
        server.server_close()


def test_chat_unit_answer_carries_checks_without_http(monkeypatch):
    """The unit layer: six checks, one figure each, straight from recompute."""
    reply = qa_chat.answer("what is the lowest balance?", session_key="tenant-unit")
    assert reply.checks is not None
    assert [item.area for item in reply.checks.checks] == list(verification.AREAS)
    for item in reply.checks.checks:
        assert item.figure == expected_figure(item.area)


def test_chat_reply_carries_the_fleet_checks_and_not_the_sample_panel(env):
    """The six checks travel in the reply; a tenant page shows no sample panel."""
    _, tenant, _ = env
    client = Client(env[0])
    client.accept(tenant["email"], tenant["token"])
    data = ask(client, client.csrf(), "what is the lowest balance?")
    checks = data["checks"]
    assert [item["area"] for item in checks["checks"]] == list(verification.AREAS)
    for item in checks["checks"]:
        assert item["figure"], f"{item['area']} has no figure"

    # The separate sample panel is not rendered on a tenant page.
    status, page, _ = client.get("/portal")
    assert status == 200
    assert "Fleet reference checks (separate sample)" not in page


def test_all_lanes_failing_stops_every_lane_and_shows_no_figure(env, monkeypatch):
    """A total recompute failure stops every lane and prints no number."""

    def boom(area, dataset=None):
        raise RuntimeError("injected recompute failure")

    monkeypatch.setattr(verification, "recompute", boom)
    _, tenant, _ = env
    client = Client(env[0])
    client.accept(tenant["email"], tenant["token"])
    data = ask(client, client.csrf(), "what is the lowest balance?")

    checks = data["checks"]
    assert checks["all_ok"] is False
    assert checks["stopped"] == list(verification.AREAS)
    assert all(item["status"] == "stopped" and item["figure"] == "" for item in checks["checks"])
    assert data["reply"].count("No figure from that lane is shown") == 6


def test_prepare_reply_carries_checks_and_still_needs_approval(env):
    """A prepared pack carries the six checks and creates no approval."""
    from cashflow import mcp_server

    _, tenant, _ = env
    client = Client(env[0])
    client.accept(tenant["email"], tenant["token"])
    data = ask(client, client.csrf(), "prepare a pack for the early payment offer")

    assert data["action_id"] == "offer_early_payment_2pct"
    assert data["checks"] is not None and data["checks"]["all_ok"] is True
    assert all(item["status"] == "ok" for item in data["checks"]["checks"])
    state = mcp_server.load_state(f"tenant-{tenant['tenant_id']}")
    assert state["approvals"] == {}
    assert state["sends"] == {}

    status, page, _ = client.get("/chat")
    assert status == 200
    assert "Fleet reference checks (separate sample)" in page
    for item in data["checks"]["checks"]:
        assert item["figure"] in page


def test_checks_are_not_supplied_by_a_model(monkeypatch):
    """A model lane that answers cannot put a number into the checks."""
    import cashflow.qa_model as qa_model

    def poisoned(*args, **kwargs):
        raise AssertionError("the model lane must not run for a deterministic answer")

    monkeypatch.setattr(qa_model, "choose_action", poisoned)
    reply = qa_chat.answer("what is the lowest balance?", session_key="tenant-unit")
    assert reply.checks is not None
    assert reply.checks.all_ok
    assert all(item.status == "ok" for item in reply.checks.checks)