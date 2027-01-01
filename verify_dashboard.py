#!/usr/bin/env python3
"""Acceptance check for the Qafloor demo dashboard built to DASHBOARD-BRIEF.md.

Renders the page with qf_demo.render_demo_page (no live server, no network) and
prints one line per check. Exits 0 only when every check passes; on failure it
names the missing item.

Run: python3 design/verify_dashboard.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_SRC = ROOT.parent / "app" / "src"
sys.path.insert(0, str(APP_SRC))

from cashflow.web import qf_demo  # noqa: E402

HTML_PATH = (
    APP_SRC
    / "cashflow"
    / "web"
    / "static"
    / "qafloor-dashboard"
    / "aurora-demo"
    / "index.html"
)
JS_PATH = HTML_PATH.with_name("dashboard.js")

RESULTS: list[tuple[str, bool, str]] = []


def check(cid: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((cid, bool(ok), detail))


def must(cid: str, condition: bool, detail: str = "") -> None:
    check(cid, condition, detail if condition else "MISSING")


def page(**kwargs: str) -> str:
    return qf_demo.render_demo_page(**kwargs)


def block(page_html: str, name: str) -> str:
    start = page_html.find(f'data-block="{name}"')
    if start == -1:
        return ""
    end = page_html.find(f'data-block-end="{name}"', start)
    return page_html[start:end if end != -1 else len(page_html)]


# ---------------------------------------------------------------- content
raw = HTML_PATH.read_text(encoding="utf-8") if HTML_PATH.exists() else ""
must("file-exists", HTML_PATH.exists() and len(raw) > 20000, f"{len(raw)} bytes")

try:
    html = page()
    rendered = True
except Exception as exc:  # noqa: BLE001
    html = ""
    rendered = False
    print(f"RENDER FAIL {exc}")
must("render", rendered, "qf_demo.render_demo_page()")
must("no-leftover-tokens", "{{" not in html, "no unresolved {{TOKEN}}")
must("no-template-layout-tokens", "class=\"view\"" in html, "view sections rendered")

# Four views and their nav names.
for view, nav in (
    ("overview", "Overview"),
    ("ledger", "Ledger"),
    ("forecast", "Forecast"),
    ("approvals", "Approvals"),
):
    must(f"view-{view}", f'id="view-{view}"' in html and f'data-view="{view}"' in html, "section present")
    must(f"nav-{view}", f'href="#{view}"' in html and f">{nav}<" in html, f"rail link {nav}")

# The three questions on the first screen.
questions = {
    "q1": "What is my cash today, and when does it run out?",
    "q2": "What changed this week?",
    "q3": "What needs my decision or approval now?",
}
for key, question in questions.items():
    must(f"question-{key}", question in html, "question on the first screen")

# Every block carries all five state hooks.
for name in ("cash", "changed", "decisions", "ledger", "forecast", "approvals"):
    body = block(html, name)
    must(f"block-{name}-present", body != "", "block rendered")
    for state in ("ds-ready", "ds-loading", "ds-empty", "ds-error", "ds-stale"):
        must(f"block-{name}-{state}",
             re.search(rf'class="[^"]*\b{state}\b[^"]*"', body) is not None,
             "state panel present")

# The four required state strings per block, from the brief.
state_strings = {
    "cash": ("No ledger yet. Import a CSV or connect your books.", "We could not read your cash. Try again."),
    "changed": ("Nothing recorded yet this week.", "We could not load this week's activity."),
    "decisions": ("Nothing waiting on you.", "We could not load your decisions."),
    "ledger": ("Nothing recorded yet this week.", "We could not load this week's activity."),
    "forecast": ("No forecast yet.", "The forecast is unavailable."),
    "approvals": ("Nothing waiting on you.", "We could not load your decisions."),
}
for name, (empty_text, error_text) in state_strings.items():
    body = block(html, name)
    must(f"block-{name}-empty-string", empty_text in body, "empty string from the brief")
    must(f"block-{name}-error-string", error_text in body, "error string from the brief")

# Forced states render every block in that state.
for state in ("loading", "empty", "error", "stale"):
    forced = page(state=state)
    count = sum(forced.count(f'data-block="{name}" data-ds="{state}"') for name in
                ("cash", "changed", "decisions", "ledger", "forecast", "approvals"))
    must(f"forced-{state}-all-blocks", count == 6, f"6 blocks in {state} (found {count})")
    ready = sum(forced.count(f'data-block="{name}" data-ds="ready"') for name in
                ("cash", "changed", "decisions", "ledger", "forecast", "approvals"))
    must(f"forced-{state}-no-ready", ready == 0, "no block left ready")

# Period and view parameters.
ledger30 = page(view="ledger", period=30)
must("param-view-ledger", 'id="view-ledger"' in ledger30 and 'data-period="30"' in ledger30, "view + period render")
must("param-period-90", page(period=90).count('data-period="90"') >= 1, "90-day period render")
must("param-invalid-falls-back", page(view="nope", period=99, state="nope").count('data-ds="ready"') == 6, "bad params fall back")

# Kept items from the brief.
kept = {
    "storm-backdrop": "storm-background.jpg",
    "sample-label": "SAMPLE READ ONLY. No login.",
    "read-only-badge": "Read only",
    "as-of": "As of",
    "approval-gate": "The approval gate.",
    "content-hash": "Content hash",
    "gap-not-zero": "gap, not a zero",
    "sample-data-tag": "Sample data · simulated sending · no money has moved",
    "qfa-cannot-approve": "Qa cannot approve",
}
for cid, needle in kept.items():
    must(f"kept-{cid}", needle.lower() in html.lower(), "kept from the brief")

# Removals.
removals = {
    "weather-template-word": "Weather Forecast",
    "old-person-1": "Calfin",
    "old-person-2": "Layla Hassan",
    "old-hero-title": "Cash forecast and director approvals",
    "dead-search-bell": 'id="qa-panel"',
    "search-label": ">Search<",
    "notifications-label": ">Notifications<",
    "reports-nav": ">Reports<",
    "calendar-nav": ">Calendar<",
    "settings-nav": ">Settings<",
    "no-action-row": ">No action<",
}
for cid, needle in removals.items():
    must(f"removed-{cid}", needle not in html, "item is gone")
must("no-dead-hash-links", 'href="#"' not in html, "no href=\"#\" dead links")
must("js-external", 'src="/static/qafloor-dashboard/aurora-demo/dashboard.js"' in html, "external dashboard.js")
must("js-file-exists", JS_PATH.exists() and JS_PATH.stat().st_size > 1000, f"{JS_PATH.stat().st_size if JS_PATH.exists() else 0} bytes")
STORM = HTML_PATH.parent / "assets" / "storm-background.jpg"
must(
    "backdrop-absolute",
    'url("/static/qafloor-dashboard/aurora-demo/assets/storm-background.jpg")' in html,
    "storm background uses the absolute static path",
)
must("backdrop-asset-exists", STORM.exists() and STORM.stat().st_size > 1000, f"{STORM.stat().st_size if STORM.exists() else 0} bytes")

# Layout tokens from DESIGN.md, one accent only.
must("token-canvas", "#04121b" in html.lower(), "canvas #04121B")
must("token-green", "hsl(119 99% 46%)" in html, "one green accent")
must("token-no-shell-blue", "3290ed" not in html.lower(), "no second (shell blue) accent")
must("token-sora", "Sora" in html, "Sora display")
must("token-inter", "Inter" in html, "Inter body")
must("token-max-1440", "max-width:1440px" in html, "1440px max")
must("token-rail-244", "244px" in html, "244px rail")
must("token-breakpoints", all(bp in html for bp in ("1180px", "900px", "560px")), "1180 / 900 / 560 breakpoints")
must("no-horizontal-scroll-source", "overflow-x:auto" in html and "min-width:720px" in html, "table scrolls inside its panel, page does not")

# Real data, not invented.
for figure in (
    "AED 145,000.00",
    "AED 234,000.00",
    "AED 345,000.00",
    "AED 14,000.00",
    "AED -82,000.00",
    "AED 12,080.00",
    "AED 34,000.00",
):
    must(f"data-{figure.replace(' ', '_').replace('.', '_').replace('-', 'm')}", figure in html, "figure from the engine")
must("data-19-events", "19" in html and "19-event" in html.lower(), "19-event ledger referenced")
must("data-96k", "AED 96,000.00" in html, "large invoice figure")
must("data-early-2", "AED 1,920.00" in html and "AED 94,080.00" in html, "early payment cost and receipt")
must("data-deadline", "8 Jan 2027" in html, "decision deadline")

# The sample pack, when one exists, carries its real status and hash.
has_pack = "Prepared, waiting for director" in html or "No pack prepared yet" in html
must("pack-present-or-empty", has_pack, "pack summary rendered")

# Signed-in workspace links are real routes, and only appear with a session.
signed = page(signed_in=True, csrf="verify-csrf")
for href in ("/room/agent", "/chat", "/portal", "/history", "/settings"):
    slug = href.strip("/").replace("/", "-")
    must(f"signed-link-{slug}", f'href="{href}"' in signed, f"link {href} when signed in")
must("signed-signout", 'action="/logout"' in signed and 'name="csrf_token"' in signed,
     "POST sign out with CSRF")
must("signed-no-login", 'href="/login"' not in signed, "no public sign-in link when signed in")
must("workspace-group", 'aria-label="Workspace"' in signed, "workspace group present")
for href in ("/room/agent", "/chat", "/portal", "/history", "/settings"):
    slug = href.strip("/").replace("/", "-")
    must(f"unsigned-no-{slug}", f'href="{href}"' not in page(), f"link {href} hidden when signed out")

# Demo state switch: five buttons and client logic that moves every block.
js_text = JS_PATH.read_text(encoding="utf-8") if JS_PATH.exists() else ""
for state in ("ready", "loading", "empty", "error", "stale"):
    must(f"state-switch-{state}", f'data-state="{state}"' in html, "state button present")
must("state-switch-js",
     "Demo state switch" in js_text and "[data-block]" in js_text and "No data changed" in js_text,
     "client state switch covers every block")
must("mobile-lead", 'class="mobile-lead"' in html and "Cash today" in html
     and "Needs your decision" in html, "mobile lead present")
must("mobile-lead-figures", "AED 96,000.00" in html and "AED 1,920.00" in html
     and "AED 94,080.00" in html, "decision lead figures")
must("mobile-lead-hidden", ".mobile-lead{display:none}" in html, "mobile lead hidden on desktop")

# Print.
failed = 0
for cid, ok, detail in RESULTS:
    if not ok:
        failed += 1
    print(f"{'PASS' if ok else 'FAIL'} {cid} - {detail}")
print(f"\nSUMMARY: {len(RESULTS) - failed}/{len(RESULTS)} met")
if failed:
    print("Missing items:")
    for cid, ok, detail in RESULTS:
        if not ok:
            print(f"  - {cid}: {detail}")
sys.exit(0 if failed == 0 else 1)