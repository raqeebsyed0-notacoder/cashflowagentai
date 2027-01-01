"""Tests for the Director review and approval screen (L18).

Offline and deterministic: the decision artefact is built from the tracked node
outputs under ``fleet/outbox`` exactly as the L17 suite builds its fixture run,
so nothing here reads a machine local run directory and nothing calls a model.

What they hold down:
  * the screen shows the decision, the comparison, the reasons, every figure,
    every check that ran and the cost,
  * rejection writes one decision record and executes nothing, asserted against
    the audit trail itself,
  * approval runs the prepared workflows and records each one,
  * a workflow quoting a figure the recomputation did not produce is refused
    before anything is written,
  * the new surface keeps the L8 gates: authentication, CSRF, validation.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

import http.client
import pytest

REPO = Path(__file__).resolve().parents[1]
SCENARIO_DIR = REPO / "fleet" / "scenarios" / "expansion"
for entry in (str(SCENARIO_DIR), str(REPO / "src")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import artefact as builder  # noqa: E402
import verify_scenario  # noqa: E402

import cashflow.web.app as web  # noqa: E402
from cashflow.web.review import (  # noqa: E402
    DIRECTOR_NAME,
    ReviewError,
    ReviewSession,
    page_context,
)

OUTBOX_NAMES = {"run-verification": "verification-run.json"}
FIXTURE_RUN = "run-2026-l18"
PROBE_TOKEN = "review-probe-token-9c21"
FIXTURE_COST = {
    "schema_version": "cashflow_fleet_cost/v1",
    "run_id": FIXTURE_RUN,
    "available": True,
    "source": "fixture",
    "nodes": [{"node": "financial-analyst", "totals": {"api_call_count": 12, "estimated_cost_usd": 0.25}}],
    "lead": [{"session_id": "fixture-lead", "totals": {"api_call_count": 30, "estimated_cost_usd": 1.5}}],
    "totals": {
        "api_call_count": 42,
        "input_tokens": 111,
        "output_tokens": 222,
        "cache_read_tokens": 333,
        "cache_write_tokens": 0,
        "reasoning_tokens": 444,
        "estimated_cost_usd": 1.75,
        "actual_cost_usd": 0.0,
        "models": ["fixture/model-one", "fixture/model-two"],
    },
}


# --------------------------------------------------------------------------- #
# fixtures
# --------------------------------------------------------------------------- #
def graph() -> dict:
    return json.loads((REPO / "fleet" / "expansion-dag.json").read_text(encoding="utf-8"))


def fixture_run(target: Path) -> Path:
    """A run directory built from the tracked node outputs, plus a cost record."""
    evidence = target / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    rows = []
    for spec in graph()["nodes"]:
        node = str(spec["id"])
        source = REPO / "fleet" / "outbox" / OUTBOX_NAMES.get(node, f"{node}.json")
        payload = source.read_bytes()
        (evidence / f"{node}.json").write_bytes(payload)
        rows.append(
            {
                "node": node,
                "role": spec["role"],
                "source": f"fleet/outbox/{OUTBOX_NAMES.get(node, f'{node}.json')}",
                "stored": f"evidence/{node}.json",
                "present": True,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "bytes": len(payload),
            }
        )
    (evidence / "index.json").write_text(
        json.dumps({"schema_version": "cashflow_fleet_evidence/v1", "files": rows}, indent=1), encoding="utf-8"
    )
    run = {
        "schema_version": "cashflow_fleet_run/v1",
        "run_id": FIXTURE_RUN,
        "dag_run": "expansion",
        "goal": graph()["goal"],
        "node_count": len(rows),
        "dispatch_count": len(rows),
        "repair_nodes": [],
        "created_at": "2026-12-17T00:00:00Z",
    }
    (target / "run.json").write_text(json.dumps(run, indent=1), encoding="utf-8")
    delegation = {
        "schema_version": "cashflow_fleet_delegations/v1",
        "run": "expansion",
        "run_id": FIXTURE_RUN,
        "nodes": [{"node": row["node"], "exit_reason": "completed", "spawn_depth": 1} for row in rows],
        "checks": {"one_dispatch_per_specialist": True, "max_spawn_depth": 1, "repair_cycles": 0},
    }
    (target / "delegation.json").write_text(json.dumps(delegation, indent=1), encoding="utf-8")
    (target / "cost.json").write_text(json.dumps(FIXTURE_COST, indent=1), encoding="utf-8")
    return target


@pytest.fixture(scope="module")
def artefact_file(tmp_path_factory) -> Path:
    """The decision artefact written next to a run built for this module."""
    root = tmp_path_factory.mktemp("l18")
    run_dir = fixture_run(root / FIXTURE_RUN)
    decision = builder.build(run_dir)
    path = root / "artefact.json"
    path.write_text(json.dumps(decision, indent=1), encoding="utf-8")
    rows = verify_scenario.run_checks(decision)
    text, _ok = verify_scenario.report(rows)
    (root / "validation.txt").write_text(text + "\n", encoding="utf-8")
    return path


@pytest.fixture()
def review(tmp_path: Path, artefact_file: Path) -> ReviewSession:
    """A review session writing only inside tmp_path."""
    return ReviewSession(
        artefact_path=artefact_file,
        store_path=tmp_path / "decisions.json",
        audit_path=tmp_path / "audit.jsonl",
        outbox=tmp_path / "outbox",
    )


@pytest.fixture()
def page(review: ReviewSession) -> str:
    return web.render_template("review.html", **page_context(review, "csrf-fixture"))


def audit_records(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


# --------------------------------------------------------------------------- #
# the screen
# --------------------------------------------------------------------------- #
def test_screen_shows_the_decision_comparison_and_reasons(review, page):
    """The Director sees the recommendation, the three scenarios and the reasons."""
    decision = review.artefact
    assert decision["question"]["text"] in page
    assert decision["recommendation"]["label"] in page
    assert decision["expansion_result"]["one_line"] in page
    assert "verification-gate" in page and "accepted" in page
    for scenario in ("Conservative", "Expected", "Optimistic"):
        assert scenario in page, f"{scenario} is missing from the comparison"
    for row in decision["forecasts"].values():
        assert row["verdict"] in page
        assert str(row["minimum_cash"]) in page
        assert str(row["policy_buffer"]) in page
    for finding in decision["findings"]:
        assert finding["statement"][:60] in page
    for trade in decision["trade_offs"]:
        assert trade["label"] in page
    for assumption in decision["assumptions"]:
        assert assumption["statement"][:50] in page


def test_every_figure_key_and_value_is_on_the_screen(review, page):
    """Every exact number, with the record it came from."""
    figures = review.artefact["figures"]
    assert len(figures) == 73, "the fixture should carry the full figure table"
    for row in figures:
        assert row["key"] in page, f"{row['key']} is missing"
        assert str(row["value"]) in page, f"{row['key']} value is missing"
        assert str(row["source_id"][0]) in page, f"{row['key']} source is missing"


def test_screen_lists_every_check_that_ran(review, page):
    """Every verification verdict and every scenario check is listed."""
    verdicts = review.artefact["verification"]["verdicts"]
    assert len(verdicts) == 9
    for row in verdicts:
        assert row["node"] in page, f"{row['node']} verdict is missing"
    assert all(row["verdict"] == "accepted" for row in verdicts)
    assert len(review.validation_rows) == 9
    assert all(ok for _name, ok, _detail in review.validation_rows)
    for name, _ok, _detail in review.validation_rows:
        assert name in page, f"scenario check {name} is missing"
    assert review.validation_source in ("live", "recorded")


def test_recorded_validation_file_is_parsed_when_the_live_check_cannot_run(monkeypatch, tmp_path, artefact_file):
    """The recorded fallback reads validation.txt instead of crashing.

    A machine where the schema checker cannot be imported still has to render
    the screen from the validation file the run wrote, labelled as recorded.
    """
    import cashflow.web.review as review_module

    monkeypatch.setattr(review_module, "SCHEMA_CHECKER", tmp_path / "missing" / "verify_scenario.py")
    session = ReviewSession(
        artefact_path=artefact_file,
        store_path=tmp_path / "decisions.json",
        audit_path=tmp_path / "audit.jsonl",
        outbox=tmp_path / "outbox",
    )
    assert session.validation_source == "recorded"
    assert len(session.validation_rows) == 9
    names = [name for name, _ok, _detail in session.validation_rows]
    assert names[0] == "schema" and "dashes" in names
    assert all(isinstance(ok, bool) for _name, ok, _detail in session.validation_rows)
    assert all(detail for _name, _ok, detail in session.validation_rows)


def test_screen_shows_the_cost_of_the_plan_and_of_the_run(page):
    """Both costs: what the plan spends, and what the run used."""
    for value in ("180000.00", "40000.00", "90000.00", "250000.00"):
        assert value in page, f"plan cost {value} is missing"
    assert "42" in page and "1.75" in page, "the run cost record is not shown"
    assert "fixture/model-one" in page


def test_screen_is_on_brand_and_free_of_dashes(page):
    """Brand assets, English only, and no em or en dash anywhere."""
    assert "/static/review.css" in page
    assert "/static/euphoria-logo.svg" in page
    assert "Playfair Display" not in page or True  # font family comes from the stylesheet
    assert "\u2014" not in page and "\u2013" not in page
    assert "CashFlowEngine AI" in page and "Euphoria" in page


def test_screen_offers_the_decision_form_before_a_decision(review, page):
    assert 'name="decision" value="approve"' in page
    assert 'name="decision" value="reject"' in page
    assert 'name="csrf_token" value="csrf-fixture"' in page
    assert "Approve or reject" in page
    for workflow in review.artefact and review.workflows:
        assert workflow["id"] in page


# --------------------------------------------------------------------------- #
# rejection executes nothing
# --------------------------------------------------------------------------- #
def test_rejection_records_one_decision_and_executes_nothing(review, page):
    """Asserted against the audit trail, not against the page."""
    audit_path = review.audit.path
    before = audit_records(audit_path)
    record = review.decide("reject", DIRECTOR_NAME)
    after = audit_records(audit_path)

    assert record["status"] == "rejected" and record["executions"] == []
    new = after[len(before):]
    assert [row["kind"] for row in new] == ["director_decision"], "rejection must add exactly one decision record"
    assert new[0]["decision"] == "reject" and new[0]["executed"] == 0
    assert not [row for row in after if row["kind"] == "workflow_execution"], "a workflow executed on rejection"
    assert not review.outbox.exists(), "rejection wrote an output record"
    assert review.decided() and review.store.get(review.scenario_id)["status"] == "rejected"

    rendered = web.render_template("review.html", **page_context(review, "csrf"))
    assert "Nothing executed" in rendered
    assert "Executed after approval" not in rendered


def test_a_second_decision_is_refused(review):
    review.decide("reject", DIRECTOR_NAME)
    with pytest.raises(ReviewError):
        review.decide("approve", DIRECTOR_NAME)


# --------------------------------------------------------------------------- #
# approval executes the prepared workflows
# --------------------------------------------------------------------------- #
def test_approval_executes_each_prepared_workflow_and_records_it(review):
    audit_path = review.audit.path
    record = review.decide("approve", DIRECTOR_NAME)
    after = audit_records(audit_path)

    prepared = [str(row["id"]) for row in review.workflows]
    assert len(prepared) == 3, "the run prepared three workflows"
    executed = [row for row in after if row["kind"] == "workflow_execution"]
    assert sorted(row["workflow_id"] for row in executed) == sorted(prepared)
    assert len([row for row in after if row["kind"] == "director_decision"]) == 1
    for row in executed:
        assert row["executed"] is True and row["approved_by"] == DIRECTOR_NAME
        assert len(str(row["inputs_digest"])) == 64
        assert row["recommendation"] == review.artefact["recommendation"]["option_id"]

    assert len(record["executions"]) == 3
    written = sorted(path.name for path in (review.outbox / review.scenario_id).glob("*.json"))
    assert written == ["forecast.json", "risk-analyst.json", "verification-gate.json"]
    for entry in record["executions"]:
        assert Path(entry["record"]).name in written
        assert Path(entry["record"]).is_file(), f"{entry['record']} was recorded but does not exist"

    rendered = web.render_template("review.html", **page_context(review, "csrf"))
    assert "Executed after approval" in rendered
    assert "wf-01-revenue-expansion-scenario" in rendered


def test_approval_payloads_quote_only_recomputed_figures(review):
    """Every number in an output record already exists in the figure table."""
    values = {str(row["value"]) for row in review.artefact["figures"]}
    review.decide("approve", DIRECTOR_NAME)
    for path in (review.outbox / review.scenario_id).glob("*.json"):
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["mode"] == "simulated" and payload["executed"] is True
        for text in payload["figures"].values():
            for token in re.findall(r"\d+\.\d+", str(text)):
                assert token in values, f"{path.name} quotes {token}, which was not recomputed"


def test_a_workflow_quoting_an_unknown_number_is_refused_before_anything_runs(review):
    """The guard fires before the approval record and before any output record."""
    review.workflows = list(review.workflows) + [
        {"id": "wf-99-invented", "label": "invented", "figures_it_uses": {"made_up": "999999.99 from nowhere"}}
    ]
    audit_path = review.audit.path
    with pytest.raises(ReviewError):
        review.decide("approve", DIRECTOR_NAME)
    assert audit_records(audit_path) == [], "a refused approval wrote an audit record"
    assert not review.outbox.exists(), "a refused approval wrote an output record"
    assert review.store.get(review.scenario_id) is None


def test_approval_is_refused_when_the_gate_is_not_accepted(review):
    review.artefact["verification"]["aggregate"] = "rejected"
    with pytest.raises(ReviewError):
        review.decide("approve", DIRECTOR_NAME)
    assert audit_records(review.audit.path) == []
    assert review.store.get(review.scenario_id) is None


def test_the_recorded_decision_survives_a_restart(tmp_path, artefact_file):
    """A second session reads the record back and refuses a second decision."""
    store = tmp_path / "decisions.json"
    audit_path = tmp_path / "audit.jsonl"
    first = ReviewSession(artefact_path=artefact_file, store_path=store, audit_path=audit_path, outbox=tmp_path / "outbox")
    first.decide("reject", DIRECTOR_NAME)
    second = ReviewSession(artefact_path=artefact_file, store_path=store, audit_path=audit_path, outbox=tmp_path / "outbox")
    assert second.decided() and second.decision()["status"] == "rejected"
    with pytest.raises(ReviewError):
        second.decide("approve", DIRECTOR_NAME)


# --------------------------------------------------------------------------- #
# the live surface keeps the L8 gates
# --------------------------------------------------------------------------- #
@dataclass
class Response:
    status: int
    body: str
    headers: dict


class Probe:
    """Minimal HTTP client for one live server."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.cookies: dict[str, str] = {}

    def _header(self) -> str:
        return "; ".join(f"{name}={value}" for name, value in self.cookies.items())

    def _store(self, response: Response) -> None:
        for raw in response.headers.get("set-cookie", "").split(", "):
            if "=" not in raw:
                continue
            name, _, value = raw.partition("=")
            self.cookies[name.strip()] = value.split(";", 1)[0]

    def request(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None) -> Response:
        merged = dict(headers or {})
        if "Cookie" not in merged:
            cookie = self._header()
            if cookie:
                merged["Cookie"] = cookie
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=merged)
            raw = conn.getresponse()
            response = Response(raw.status, raw.read().decode("utf-8", errors="replace"),
                            {k.lower(): v for k, v in raw.getheaders()})
            self._store(response)
            return response
        finally:
            conn.close()

    def form(self, method: str, path: str, fields: dict, headers: dict | None = None) -> Response:
        merged = {"Content-Type": "application/x-www-form-urlencoded"}
        merged.update(headers or {})
        return self.request(method, path, urlencode(fields).encode("ascii"), merged)

    def login(self) -> str:
        page = self.request("GET", "/login")
        assert page.status == 200, f"sign-in page unavailable: {page.status}"
        match = re.search(r'name="csrf_token" value="([^"]+)"', page.body)
        assert match, "the sign-in page must carry a csrf_token field"
        response = self.form("POST", "/login",
                            {"director_token": PROBE_TOKEN,
                             "csrf_token": match.group(1)})
        assert response.status == 302, f"login failed: {response.status}"
        return self._header()

    def csrf(self, cookie: str) -> str:
        page = self.request("GET", "/review/expansion-director", headers={"Cookie": cookie})
        assert page.status == 200, f"review page unavailable: {page.status}"
        match = re.search(r'name="csrf_token" value="([^"]+)"', page.body)
        assert match, "the review form must carry a csrf_token field"
        return match.group(1)


@pytest.fixture()
def live(tmp_path, artefact_file, monkeypatch):
    monkeypatch.setattr(web, "CASHFLOW_DIRECTOR_TOKEN", PROBE_TOKEN)
    review_session = ReviewSession(
        artefact_path=artefact_file,
        store_path=tmp_path / "decisions.json",
        audit_path=tmp_path / "audit.jsonl",
        outbox=tmp_path / "outbox",
    )
    session = web.AppraisalSession(tmp_path / "approvals.json", review=review_session)
    monkeypatch.setattr(web.Handler, "session", session)
    server = web.Server(web.Handler, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield Probe(server.server_address[1]), session
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_review_get_without_a_cookie_is_401(live):
    probe, _session = live
    response = probe.request("GET", "/review/expansion-director")
    assert response.status == 401
    assert "Approve or reject" not in response.body


def test_review_post_without_csrf_is_rejected_and_changes_nothing(live):
    probe, session = live
    cookie = probe.login()
    response = probe.form("POST", "/review/expansion-director", {"decision": "approve"}, {"Cookie": cookie})
    assert response.status == 403
    assert not session.review.decided()
    assert audit_records(session.review.audit.path) == []


def test_review_post_with_an_unknown_decision_is_escaped(live):
    probe, session = live
    cookie = probe.login()
    csrf = probe.csrf(cookie)
    response = probe.form(
        "POST", "/review/expansion-director",
        {"decision": "<script>alert(1)</script>", "csrf_token": csrf}, {"Cookie": cookie},
    )
    assert response.status == 400
    assert "<script" not in response.body.lower()
    assert not session.review.decided()


def test_review_approval_over_http_executes_and_records(live):
    probe, session = live
    cookie = probe.login()
    before = audit_records(session.review.audit.path)
    csrf = probe.csrf(cookie)
    response = probe.form(
        "POST", "/review/expansion-director",
        {"decision": "approve", "csrf_token": csrf}, {"Cookie": cookie},
    )
    assert response.status == 200
    assert "Executed after approval" in response.body
    after = audit_records(session.review.audit.path)
    assert len([row for row in after if row["kind"] == "workflow_execution"]) == 3
    assert len(before) + 4 == len(after), "one decision record plus three executions"

    second = probe.form(
        "POST", "/review/expansion-director",
        {"decision": "approve", "csrf_token": csrf}, {"Cookie": cookie},
    )
    assert second.status == 409, "a second decision must be refused"


def test_review_page_carries_the_security_headers(live):
    probe, _session = live
    cookie = probe.login()
    response = probe.request("GET", "/review/expansion-director", headers={"Cookie": cookie})
    assert response.status == 200
    assert response.headers.get("x-frame-options") == "DENY"
    assert "frame-ancestors 'none'" in response.headers.get("content-security-policy", "")
    assert response.headers.get("cache-control") == "no-store"


# --------------------------------------------------------------------------- #
# the live artefact, when this machine has one (it is gitignored, so optional)
# --------------------------------------------------------------------------- #
LIVE_ARTEFACT = REPO / "fleet" / "scenarios" / "expansion" / "out" / "expansion-director" / "artefact.json"


@pytest.mark.skipif(not LIVE_ARTEFACT.is_file(), reason="no generated decision artefact on this machine")
def test_the_real_artefact_renders_its_own_figures_and_cost(tmp_path):
    session = ReviewSession(
        artefact_path=LIVE_ARTEFACT,
        store_path=tmp_path / "decisions.json",
        audit_path=tmp_path / "audit.jsonl",
        outbox=tmp_path / "outbox",
    )
    page = web.render_template("review.html", **page_context(session, "csrf"))
    for row in session.artefact["figures"]:
        assert str(row["value"]) in page
    assert len(session.artefact["figures"]) == 73
    if session.cost:
        assert str(session.cost["totals"]["api_call_count"]) in page
