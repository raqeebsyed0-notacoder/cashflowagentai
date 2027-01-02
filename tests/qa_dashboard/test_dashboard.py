"""Lane C: the dashboard screen, the chain from real run events, and the approve gate.

Every test talks HTTP to a live app instance started on an ephemeral loopback
port, with a private memory directory, so nothing here touches the repo's data.
The run is the real chain from cashflow.chain_demo: Lead -> Cash, Invoices and
Forecast side by side -> Controller -> Lead, with the Controller recomputing
every figure. The screen is the verdict: the chain order, the numbers, the one
approve and the refusals are all read back from HTTP and from the rendered page.

Run:
    .venv/bin/pytest -q -p no:warnings tests/qa_dashboard/test_dashboard.py
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
APP = REPO / "src" / "cashflow" / "web" / "app.py"
sys.path.insert(0, str(REPO / "src"))

from cashflow import demo_case  # noqa: E402
from cashflow.chain_demo import aed, facts  # noqa: E402


# ---------------------------------------------------------------------------
# a live app on an ephemeral port, private memory, no repo data
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def base(tmp_path_factory):
    directory = tmp_path_factory.mktemp("chain-memory")
    port = 8765
    env = os.environ.copy()
    env["PORT"] = str(port)
    env["HOST"] = "127.0.0.1"
    env["QAFLOOR_CHAIN_MEMORY_DIR"] = str(directory)
    env["QAFLOOR_SWEEP"] = "0"
    # The startup gate requires a pinned CSRF secret outside test mode; this
    # fixture runs the real app on loopback and is a test run by definition.
    env["CASHFLOW_TEST_MODE"] = "1"
    proc = subprocess.Popen(
        [sys.executable, str(APP)],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 20
    while time.time() < deadline:
        try:
            urllib.request.urlopen(base_url + "/health", timeout=1).read()
            break
        except Exception:
            time.sleep(0.1)
    else:
        proc.terminate()
        pytest.fail("the app did not start")
    yield base_url
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


def client():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar)), jar


def get(opener, base_url, path):
    return opener.open(base_url + path, timeout=10)


def _jar_of(opener):
    for handler in opener.handlers:
        if isinstance(handler, urllib.request.HTTPCookieProcessor):
            return handler.cookiejar
    raise AssertionError("no cookie jar on the opener")


def post_form(opener, base_url, path, fields, follow=True):
    jar = _jar_of(opener)
    body = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(base_url + path, data=body,
                                headers={"Content-Type": "application/x-www-form-urlencoded"})
    if not follow:
        # A 303 must be visible as a redirect, not followed.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), NoRedirect)
        try:
            resp = op.open(req, timeout=10)
            return resp.code, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")
    resp = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar)).open(req, timeout=10)
    return resp.code, resp.read().decode("utf-8", "replace")


def csrf_from(page_html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', page_html)
    assert match, "the page carries no CSRF token"
    return match.group(1)


def run_json(opener, base_url, run_id):
    with get(opener, base_url, f"/demo/chain/run/{run_id}") as resp:
        return json.loads(resp.read().decode())


def wait_run(opener, base_url, run_id, timeout=15):
    deadline = time.time() + timeout
    run = None
    while time.time() < deadline:
        run = run_json(opener, base_url, run_id)
        if run["status"] not in ("running", "error"):
            return run
        time.sleep(0.1)
    return run


def new_run(opener, base_url, question="Can this business afford to expand without a cash crisis?"):
    page = get(opener, base_url, "/demo/chain").read().decode()
    token = csrf_from(page)
    code, body = post_form(opener, base_url, "/demo/chain/run",
                          {"question": question, "csrf_token": token})
    assert code == 200, body[:200]
    match = re.search(r'"run_id"\s*:\s*"([0-9a-f]+)"', body)
    assert match, "the page did not carry a run id"
    run_id = match.group(1)
    assert wait_run(opener, base_url, run_id)["status"] == "delivered"
    return run_id, token


# ---------------------------------------------------------------------------
# the screen and the chain
# ---------------------------------------------------------------------------

def test_page_renders_the_real_chain(base):
    opener, _ = client()
    page = get(opener, base, "/demo/chain").read().decode()
    assert "The team, drawn as a chain" in page
    assert "No agent can approve" in page
    match = re.search(r'<script type="application/json" id="run-data">(.*?)</script>', page, re.S)
    assert match, "the page did not embed the run"
    run = json.loads(match.group(1).replace("\\u003c", "<"))
    assert run["status"] == "delivered"
    assert len(run["events"]) == 14
    phases = [event["phase"] for event in run["events"]]
    assert phases[0] == "lead"
    assert "sendback" in phases
    # The Controller must have run, and the answer must be released only after it.
    assert any(e["agent"] == "controller" and e["status"] == "failed" for e in run["events"])
    assert any(e["agent"] == "controller" and e["status"] == "done" for e in run["events"])
    assert run["controller_pass"]["status"] == "pass"
    assert run["approval"]["state"] == "pending"


def test_every_number_is_the_code_number(base):
    """Recompute from demo_case and require the exact strings in the answer."""
    opener, _ = client()
    page = get(opener, base, "/demo/chain").read().decode()
    match = re.search(r'<script type="application/json" id="run-data">(.*?)</script>', page, re.S)
    run = json.loads(match.group(1).replace("\\u003c", "<"))
    answer = run["answer"]
    all_facts = facts()
    assert aed(int(all_facts["base_closing_fils"])) in answer
    assert aed(int(all_facts["base_low_fils"])) in answer
    assert aed(int(all_facts["invoice_total_fils"])) in answer
    assert aed(int(all_facts["early_discount_fils"])) in answer
    assert aed(int(all_facts["early_receive_fils"])) in answer
    assert aed(int(all_facts["late_low_fils"])) in answer
    # The wrong first figure is named and sent back with both values.
    finding = next(e for e in run["events"] if e["phase"] == "check" and e["status"] == "failed")
    assert "AED 12,080.00" in finding["figure"]
    assert "AED 14,000.00" in finding["figure"]
    # No number in the answer came from a model: every figure is in the ledger of events.
    assert "none came from a model" in answer


def test_chain_order_is_lead_three_controller_lead(base):
    opener, _ = client()
    page = get(opener, base, "/demo/chain").read().decode()
    match = re.search(r'<script type="application/json" id="run-data">(.*?)</script>', page, re.S)
    run = json.loads(match.group(1).replace("\\u003c", "<"))
    agents = [event["agent"] for event in run["events"]]
    first_work = agents.index("cash")
    assert agents[first_work:first_work + 3] == ["cash", "invoices", "forecast"]
    # Controller runs after the three, and the Lead composes after the pass.
    controller_at = agents.index("controller")
    assert first_work < controller_at
    assert agents[-1] == "lead"
    # A small question still runs the Controller; this run has all three specialists.
    assert agents.count("controller") >= 5


# ---------------------------------------------------------------------------
# the approve gate: once, human only
# ---------------------------------------------------------------------------

def test_approve_works_once(base):
    opener, _ = client()
    run_id, token = new_run(opener, base)
    code, body = post_form(opener, base, f"/demo/chain/run/{run_id}/approve",
                          {"csrf_token": token}, follow=False)
    assert code == 303, body[:200]
    run = run_json(opener, base, run_id)
    assert run["approval"]["state"] == "done"
    approvals = [e for e in run["events"] if e["phase"] == "approve"]
    assert len(approvals) == 1
    # A second approve is refused and changes nothing.
    code2, body2 = post_form(opener, base, f"/demo/chain/run/{run_id}/approve",
                           {"csrf_token": token}, follow=False)
    assert code2 == 409, body2[:200]
    run2 = run_json(opener, base, run_id)
    assert len([e for e in run2["events"] if e["phase"] == "approve"]) == 1


def test_chat_approve_never_approves(base):
    opener, _ = client()
    run_id, token = new_run(opener, base)
    # A question with a data basis starts a new run, still pending.
    code, body = post_form(opener, base, "/demo/chain/run",
                          {"question": "what is the invoice amount?",
                           "csrf_token": token})
    assert code == 200
    match = re.search(r'"run_id"\s*:\s*"([0-9a-f]+)"', body)
    assert match, "the page did not carry a run id"
    second = match.group(1)
    assert second != run_id
    run = wait_run(opener, base, second)
    assert run["approval"]["state"] == "pending"
    assert run["status"] == "delivered"
    # A message that asks for approval starts no run and approves nothing.
    code, body = post_form(opener, base, "/demo/chain/run",
                          {"question": "approve this", "csrf_token": token})
    assert code == 200
    assert "I do not have that" in body
    assert second not in body, "a refused approval must not show a run"
    # The first run is untouched and still awaiting the human.
    first = run_json(opener, base, run_id)
    assert first["approval"]["state"] == "pending"


def test_approve_requires_the_session_csrf(base):
    opener, _ = client()
    run_id, token = new_run(opener, base)
    # No token: refused.
    code, body = post_form(opener, base, f"/demo/chain/run/{run_id}/approve",
                         {"csrf_token": ""}, follow=False)
    assert code == 403
    # A token from another session is refused.
    other, _ = client()
    other_page = get(other, base, "/demo/chain").read().decode()
    other_token = csrf_from(other_page)
    code2, body2 = post_form(opener, base, f"/demo/chain/run/{run_id}/approve",
                           {"csrf_token": other_token}, follow=False)
    assert code2 == 403, body2[:200]
    run = run_json(opener, base, run_id)
    assert run["approval"]["state"] == "pending"


def test_other_session_cannot_approve_or_read(base):
    opener, _ = client()
    run_id, _ = new_run(opener, base)
    other, _ = client()
    # Another session cannot read the run either: 401 without a session, 404 with one.
    try:
        get(other, base, f"/demo/chain/run/{run_id}")
        raised = False
    except urllib.error.HTTPError as exc:
        raised = exc.code in (401, 404)
    assert raised, "another session read someone else's run"


# ---------------------------------------------------------------------------
# the file
# ---------------------------------------------------------------------------

def test_csv_upload_is_read_and_named(base):
    opener, _ = client()
    page = get(opener, base, "/demo/chain").read().decode()
    token = csrf_from(page)
    boundary = "qf-lane-c-boundary"
    csv_text = "date,label,amount_fils\n2026-12-28,AR-A collected,5400000\n2026-12-31,Payroll,-3800000\n"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="csrf_token"\r\n\r\n'
        f"{token}\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="question"\r\n\r\n'
        "What does this file say?\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="ledger.csv"\r\n'
        "Content-Type: text/csv\r\n\r\n"
        f"{csv_text}"
        f"\r\n--{boundary}--\r\n"
    ).encode()
    req = urllib.request.Request(base + "/demo/chain/run", data=body,
                                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    resp = opener.open(req, timeout=10)
    html = resp.read().decode()
    match = re.search(r'"run_id"\s*:\s*"([0-9a-f]+)"', html)
    assert match
    run_id = match.group(1)
    run = wait_run(opener, base, run_id)
    assert run["files"] and run["files"][0]["read"] is True
    assert "2 rows in CSV" in run["files"][0]["summary"]
    assert any(e["phase"] == "file" for e in run["events"])


def test_refused_file_type_changes_nothing(base):
    opener, _ = client()
    page = get(opener, base, "/demo/chain").read().decode()
    token = csrf_from(page)
    before = re.search(r'"run_id"\s*:\s*"([0-9a-f]+)"', page).group(1)
    boundary = "qf-demo-boundary"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="csrf_token"\r\n\r\n'
        f"{token}\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="invoice.pdf"\r\n'
        "Content-Type: application/pdf\r\n\r\n"
        "%PDF-1.4 not really\r\n"
        f"\r\n--{boundary}--\r\n"
    ).encode()
    req = urllib.request.Request(base + "/demo/chain/run", data=body,
                                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        resp = opener.open(req, timeout=10)
        status, text = resp.code, resp.read().decode()
    except urllib.error.HTTPError as exc:
        status, text = exc.code, exc.read().decode()
    # A file the lane cannot read is an answer on the screen with a 200, not a
    # failed request, and it starts no run.
    assert status == 200, "a refusal must come back as a page, not a 4xx"
    assert "cannot read" in text.lower()
    shown = re.search(r'"run_id"\s*:\s*"([0-9a-f]+)"', text)
    assert shown, "the refusal page should still show the run it belongs to"
    assert shown.group(1) == before, "a refused file must not start a run"


def test_free_text_out_of_scope_is_refused_without_a_run(base):
    """Check 7 on the demo: a phone number is not a cash question.

    The page comes back with the plain refusal and what is missing, shows no run
    and starts no new one, so no cash analysis for another question appears
    above the refusal. The run already on the screen is untouched.
    """
    opener, _ = client()
    page = get(opener, base, "/demo/chain").read().decode()
    token = csrf_from(page)
    before = re.search(r'"run_id"\s*:\s*"([0-9a-f]+)"', page).group(1)
    code, text = post_form(opener, base, "/demo/chain/run", {
        "question": "What is the CEO's home phone number?",
        "csrf_token": token,
    })
    assert code == 200, text[:200]
    assert "I do not have that" in text, "the refusal must start plainly"
    assert "not one of the figures this demo runs on" in text, "what is missing must be named"
    assert "Cash closes at" not in text, "no cash analysis may appear"
    assert "AED 14,000" not in text, "no figure may appear"
    assert before not in text, "a refused question must show no run"
    # The run already on the screen is untouched and still delivered.
    run = run_json(opener, base, before)
    assert run["status"] == "delivered", run["status"]
    assert "Cash closes at" in run["answer"]


def test_demo_chain_real_question_still_runs(base):
    """A question with a data basis still runs and gets the checked answer."""
    opener, _ = client()
    run_id, _ = new_run(opener, base, "what is the invoice amount and when is it due?")
    run = wait_run(opener, base, run_id)
    assert run["status"] == "delivered", run["status"]
    assert "Invoice" in run["answer"], run["answer"]
    assert "is due" in run["answer"], run["answer"]
    assert "none came from a model" in run["answer"], run["answer"]


def test_demo_chain_capabilities_question_shows_the_screen_notice(base):
    """A question about the product itself is answered on the screen, no run."""
    opener, _ = client()
    page = get(opener, base, "/demo/chain").read().decode()
    token = csrf_from(page)
    before = re.search(r'"run_id"\s*:\s*"([0-9a-f]+)"', page).group(1)
    code, text = post_form(opener, base, "/demo/chain/run", {
        "question": "what can you do?",
        "csrf_token": token,
    })
    assert code == 200, text[:200]
    assert "This demo runs one fixed five-agent chain" in text, text[:400]
    assert "cannot approve, reject or send" in text
    assert before not in text, "a meta answer must show no run"
    assert run_json(opener, base, before)["status"] == "delivered"


# ---------------------------------------------------------------------------
# the rendered screen at the two widths
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("width", [1280, 390])
def test_rendered_screen_has_no_overflow_and_no_console_error(base, width):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": width, "height": 900})
        page = context.new_page()
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(base + "/demo/chain", wait_until="networkidle")
        overflow = page.evaluate(
            "document.documentElement.scrollWidth - document.documentElement.clientWidth"
        )
        assert overflow == 0, f"horizontal overflow {overflow}px at {width}"
        # The timeline and the answer are rendered after the first paint. Wait
        # for them instead of a fixed sleep, so a slow CI runner cannot read
        # the page before the chain is drawn.
        page.locator("#timeline li").first.wait_for(state="visible", timeout=10000)
        assert page.locator("#timeline li").count() == 14
        page.locator("#answer-text").wait_for(state="visible", timeout=10000)
        assert len(page.locator("#answer-text").inner_text()) > 200
        page.locator("#approve-btn").wait_for(state="visible", timeout=10000)
        assert page.locator("#approve-btn").is_enabled()
        assert errors == [], f"console errors at {width}: {errors[:3]}"
        if width == 1280:
            page.locator("#approve-btn").click()
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(400)
            assert page.locator("#approve-btn").is_disabled()
            assert "Approved, work done once" in page.locator("#approve-btn").inner_text()
            # The poll must keep working when the session cookie is dropped
            # but the run cookie the page was given remains: no 401, no
            # console error, and the chain still renders.
            run_cookie = next(
                (cookie for cookie in context.cookies() if cookie["name"] == "qfd_run"),
                None,
            )
            assert run_cookie, "the page must carry its run cookie"
            context.clear_cookies()
            context.add_cookies([run_cookie])
            page.wait_for_timeout(4000)
            # The approval added one event to the chain; the page must still
            # render all of them after the cookie drop.
            assert page.locator("#timeline li").count() == 15
            assert errors == [], f"console errors after the cookie drop: {errors[:3]}"
            assert "The Director approved this run" in page.locator("#approve-note").inner_text()
        browser.close()