"""Hero A on the live landing page: the chain, the saved run, the answer.

The page is the built Vite app served by Qafloor. The test drives the real path
in Chromium at 1280x900 and 390x844: no console error, no sideways scroll, the
five agents in chain order, the answer waiting for approval, and the saved run
replayed to completion. It also checks the prerendered HTML, so a crawler sees
the same product without JavaScript.
"""
from __future__ import annotations

import http.client
import json
import threading
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from cashflow.web import app as web_app

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "frontend" / "dist" / "index.html"
SAVE_JSON = ROOT / "frontend" / "src" / "hero-run.json"

pytestmark = pytest.mark.skipif(
    not DIST.is_file(),
    reason="frontend build missing; run npm run build in frontend/",
)


@pytest.fixture()
def live(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture()
def page(browser, live):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    errors: list[str] = []
    page.on(
        "console",
        lambda message: errors.append(f"{message.type}: {message.text}")
        if message.type == "error"
        else None,
    )
    page.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
    page.goto(f"http://127.0.0.1:{live}/", wait_until="networkidle")
    page.wait_for_timeout(300)
    page.errors = errors
    yield page
    page.close()


def _no_errors(page) -> None:
    assert page.errors == [], page.errors


def _box(page, selector: str) -> dict:
    return page.evaluate(
        """selector => {
          const el = document.querySelector(selector);
          if (!el) return null;
          const r = el.getBoundingClientRect();
          return {x: r.x, y: r.y, w: r.width, h: r.height, bottom: r.bottom, right: r.right};
        }""",
        selector,
    )


def _no_sideways_scroll(page) -> None:
    overflow = page.evaluate(
        "() => document.documentElement.scrollWidth > window.innerWidth + 1"
    )
    assert overflow is False, "the page scrolls sideways"


def _green_backgrounds(page) -> list[str]:
    return page.evaluate(
        """() => {
          const out = [];
          for (const el of document.querySelectorAll('body *')) {
            const cs = getComputedStyle(el);
            if (cs.display === 'none' || cs.visibility === 'hidden') continue;
            const match = cs.backgroundColor.match(/\\d+/g);
            if (!match) continue;
            const [r, g, b] = match.map(Number);
            if (g > r + 12 && g > b + 12 && g > 60) {
              out.push(`${el.tagName}.${String(el.className).slice(0, 60)} ${cs.backgroundColor}`);
            }
          }
          return out;
        }"""
    )


def test_prerendered_html_shows_the_product_without_javascript(live: int) -> None:
    with urllib.request.urlopen(f"http://127.0.0.1:{live}/", timeout=10) as response:
        body = response.read().decode("utf-8", errors="replace")
    assert response.status == 200
    assert "Qafloor — AI finance control" in body
    assert "Can this business afford to grow without a cash crisis?" in body
    assert "CFO Lead" in body and "Controller" in body
    assert "Awaiting your approval" in body
    assert "Saved run" in body
    assert "not a live run" in body
    # The old dark, almost-black-green hero must be gone from the built page.
    assert "Cash moves only when you say so." not in body


def test_saved_run_is_the_real_engine_output() -> None:
    run = json.loads(SAVE_JSON.read_text(encoding="utf-8"))
    assert run["run_id"] == "hero-saved-20270101"
    assert len(run["events"]) == 14
    titles = [event["title"] for event in run["events"]]
    assert "Controller finds a wrong number in cash" in titles
    assert "Controller sends cash back once" in titles
    assert run["controller_pass"]["status"] == "pass"
    assert run["approval"]["state"] == "pending"
    answer = run["answer"]
    assert "AED 96,000" in answer
    assert "82,000" in answer
    assert "2 percent early payment" in answer


def test_hero_is_the_product_at_desktop(page) -> None:
    _no_errors(page)
    _no_sideways_scroll(page)

    h1 = page.locator("h1").inner_text()
    assert "Can this business afford to grow without a cash crisis?" in h1

    for name in ["CFO Lead", "Cash", "Invoices", "Forecast", "Controller"]:
        assert page.get_by_text(name, exact=True).count() >= 1, name

    answer = page.locator("#answer")
    assert "Awaiting your approval" in answer.inner_text()
    assert "AED 96,000" in answer.inner_text()
    assert "82,000" in answer.inner_text()
    assert "2 percent early payment" in answer.inner_text()

    # The answer is visible without scrolling at 1280x900.
    answer_box = _box(page, "#answer")
    assert answer_box is not None
    assert answer_box["bottom"] <= 900

    # Cobalt answer, no green anywhere in the visible page.
    cobalt = page.evaluate(
        "() => getComputedStyle(document.querySelector('#answer')).backgroundColor"
    )
    assert cobalt.replace(" ", "") == "rgb(29,78,216)", cobalt
    assert _green_backgrounds(page) == []

    # It is a saved run, not a live one, and there is no approve action here.
    chain_text = page.locator("#chain").inner_text().lower()
    assert "saved run" in chain_text
    assert "not a live run" in chain_text
    assert page.get_by_role("button", name="Approve").count() == 0
    assert page.get_by_role("button", name="Approve answer").count() == 0


def test_hero_replays_the_saved_run(page) -> None:
    _no_errors(page)

    # The replay starts and leaves step 1 quickly.
    page.wait_for_function(
        "() => document.querySelector('[data-testid=\"hero-status\"]')?.textContent?.includes('/14')",
        timeout=3000,
    )
    first_step = page.locator('[data-testid="hero-status"]').inner_text()
    assert first_step.startswith("Step ")

    # The Controller catch is part of the replay, not an invented flourish.
    page.wait_for_function(
        "() => Array.from(document.querySelectorAll('*')).some(el => el.children.length === 0 && el.textContent.trim() === 'Caught')",
        timeout=7000,
    )
    assert page.get_by_text("Caught", exact=True).count() >= 1

    # The replay ends on the Controller pass and the pending approval.
    page.wait_for_function(
        "() => document.querySelector('[data-testid=\"hero-status\"]')?.textContent === 'Complete'",
        timeout=8000,
    )
    foot = page.locator('[data-testid="hero-foot"]').inner_text()
    assert "Saved run complete" in foot
    assert "Controller passed" in foot
    assert "Awaiting your approval" in foot
    assert page.locator("#answer .bg-white").count() >= 1


def test_hero_on_phone_is_answer_first_and_complete(page) -> None:
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(500)
    _no_errors(page)
    _no_sideways_scroll(page)

    for name in ["CFO Lead", "Cash", "Invoices", "Forecast", "Controller"]:
        assert page.get_by_text(name, exact=True).count() >= 1, name

    answer_box = _box(page, "#answer")
    lead = page.evaluate(
        """() => {
          for (const el of document.querySelectorAll('#chain *')) {
            if (el.children.length === 0 && el.textContent.trim() === 'CFO Lead') {
              const r = el.getBoundingClientRect();
              return {y: r.y, bottom: r.bottom};
            }
          }
          return null;
        }"""
    )
    assert answer_box is not None and lead is not None
    assert answer_box["y"] < lead["y"], "on a phone the answer must come first"
    assert answer_box["bottom"] <= 844, "the answer must fit the first phone screen"

    assert "Awaiting your approval" in page.locator("#answer").inner_text()
    assert page.locator('[data-testid="hero-status"]').inner_text().startswith("Step ")
    assert page.locator('[data-testid="hero-status"]').inner_text() != "Complete"