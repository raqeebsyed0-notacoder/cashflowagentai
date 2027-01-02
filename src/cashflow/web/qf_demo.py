"""Read-only Qafloor demo dashboard served at /demo and the demo tenant's /room.

Every figure comes from ``cashflow.demo_case`` (the dated ledger and the
timeline engine) or from the sample director pack held in the MCP state. The
page is rendered server-side so the figures are in the HTML, and a GET never
writes a chat record. The page is deliberately read only: it has no approve,
reject, reset or send controls.

The page has four views (Overview, Ledger, Forecast, Approvals) and every
block carries its five states: ready, loading, empty, error and stale. The
state is a server render parameter (``state=``) so the demo page can show any
state without a browser; the client script adds the live view switching,
period filtering, drill-down and keyboard behaviour.
"""

from __future__ import annotations

import html
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cashflow import demo_case, mcp_server, qa_chat
from cashflow.web import room as portal_room
from cashflow.web import voice as voice_ui

DASHBOARD_DIR = (
    Path(__file__).resolve().parent / "static" / "qafloor-dashboard" / "aurora-demo"
)
TEMPLATE_PATH = DASHBOARD_DIR / "index.html"
STORM_URL = "/static/qafloor-dashboard/aurora-demo/assets/storm-background.jpg"

_VIEWS = {"overview", "ledger", "forecast", "approvals"}
_PERIODS = (7, 30, 90)
_STATES = ("ready", "loading", "empty", "error", "stale")
_MINUS = "\u2212"


def _aed(fils: int) -> str:
    """AED with two decimals and an ASCII minus for negatives."""
    return f"AED {'-' if int(fils) < 0 else ''}{abs(int(fils)) / 100:,.2f}"


def _aed_ascii(fils: int) -> str:
    """AED with an ASCII minus, for values copied into a sentence."""
    return f"AED {'-' if int(fils) < 0 else ''}{abs(int(fils)) / 100:,.2f}"


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _compact_aed(fils: int) -> str:
    """Short axis label: 145k, 0, -82k."""
    value = int(fils)
    sign = "-" if value < 0 else ""
    aed = abs(value) / 100
    if aed == 0:
        return "0"
    if aed >= 1_000_000:
        return f"{sign}{aed / 1_000_000:.1f}m"
    if aed >= 1_000:
        return f"{sign}{aed / 1_000:.0f}k"
    return f"{sign}{aed:,.0f}"


def _long_date(value: date | str) -> str:
    day = value if isinstance(value, date) else date.fromisoformat(str(value))
    return f"{day.day} {day.strftime('%b %Y')}"


def _short_date(value: date | str) -> str:
    day = value if isinstance(value, date) else date.fromisoformat(str(value))
    return f"{day.day} {day.strftime('%b %Y')}"


def _medium_date(value: date | str) -> str:
    day = value if isinstance(value, date) else date.fromisoformat(str(value))
    return f"{day.day} {day.strftime('%b')}"


def _event_type(row: dict[str, Any]) -> str:
    label = str(row["label"]).lower()
    if "invoice" in label or label.startswith("ar-"):
        return "receipts"
    if "vat" in label:
        return "vat"
    if "payroll" in label:
        return "payroll"
    if "rent" in label:
        return "rent"
    if "supplier" in label:
        return "suppliers"
    return "payments"


def _ledger_rows() -> list[dict[str, Any]]:
    """The 19 sample events with a running balance and a filter type."""
    rows = demo_case.demo_ledger("base")
    balance = demo_case.OPENING_FILS
    out: list[dict[str, Any]] = []
    for row in rows:
        amount = int(row["amount_fils"])
        balance += amount
        out.append(
            {
                "date": str(row["date"]),
                "label": str(row["label"]),
                "amount_fils": amount,
                "source_id": str(row["source_id"]),
                "type": _event_type(row),
                "direction": "in" if amount > 0 else "out",
                "running_fils": balance,
            }
        )
    return out


def _gaps(rows: list[dict[str, Any]], start: date, end: date) -> list[str]:
    """Dates in the window with no ledger entry. A gap, never a zero."""
    covered = {row["date"] for row in rows}
    out: list[str] = []
    day = start
    while day <= end:
        if day.isoformat() not in covered:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def _week_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The opening week (23-29 Dec 2026) behind the overview's second question."""
    start = demo_case.START_DATE
    end = start + timedelta(days=6)
    return [row for row in rows if start <= date.fromisoformat(row["date"]) <= end]


def _chart_points(result: demo_case.DemoResult, top: int, bottom: int) -> list[tuple[float, float]]:
    """Daily closing balances mapped onto the shared chart box."""
    points: list[tuple[float, float]] = []
    span = top - bottom if top != bottom else 1
    for item in result.timeline.days:
        x = 64.0 + (item.day / demo_case.HORIZON_DAYS) * (884.0 - 64.0)
        y = 300.0 - (item.closing_fils - bottom) / span * (300.0 - 30.0)
        points.append((x, y))
    return points


def _path(points: list[tuple[float, float]]) -> str:
    return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in points)


def _chart_svg(
    base: demo_case.DemoResult, late: demo_case.DemoResult, early: demo_case.DemoResult
) -> str:
    """The base and late curves on one axis, with the floor at AED 0."""
    top = max(base.timeline.opening_fils, late.timeline.opening_fils) + 1_000_000
    bottom = min(base.lowest_fils, late.lowest_fils) - 1_000_000
    base_d = _path(_chart_points(base, top, bottom))
    late_d = _path(_chart_points(late, top, bottom))
    early_d = _path(_chart_points(early, top, bottom))
    fill_d = (
        f"{base_d} L884.0,300.0 L64.0,300.0 Z"
    )

    def y_of(fils: int) -> float:
        span = top - bottom if top != bottom else 1
        return 300.0 - (fils - bottom) / span * (300.0 - 30.0)

    def x_of(day: int) -> float:
        return 64.0 + (day / demo_case.HORIZON_DAYS) * (884.0 - 64.0)

    floor_y = y_of(0)
    grid_rows = []
    for index in range(5):
        value = top - (top - bottom) * index / 4
        yy = 300.0 - (value - bottom) / (top - bottom) * (300.0 - 30.0)
        grid_rows.append(
            f'<line x1="64" y1="{yy:.1f}" x2="884" y2="{yy:.1f}"/>'
            f'<text x="8" y="{yy + 4:.1f}">{_compact_aed(int(round(value)))}</text>'
        )

    start = demo_case.START_DATE
    end = start + timedelta(days=demo_case.HORIZON_DAYS)
    axis_dates = [
        (0, start.strftime("%d %b"), "start"),
        (29, (start + timedelta(days=29)).strftime("%d %b"), "middle"),
        (72, (start + timedelta(days=72)).strftime("%d %b"), "middle"),
        (90, end.strftime("%d %b"), "end"),
    ]
    axis = []
    for day, label, anchor in axis_dates:
        x = x_of(day)
        text_anchor = "start" if anchor == "start" else "end" if anchor == "end" else "middle"
        axis.append(
            f'<text x="{x:.1f}" y="322" text-anchor="{text_anchor}">{label}</text>'
        )

    def annotate(
        x: float,
        y: float,
        text: str,
        *,
        anchor: str = "start",
        color: str = "#ffffff",
        dx: float = 8,
        dy: float = -10,
        size: float = 12,
    ) -> str:
        return (
            f'<text x="{x + dx:.1f}" y="{y + dy:.1f}" text-anchor="{anchor}" '
            f'fill="{color}" font-size="{size}">{html.escape(text)}</text>'
        )

    opening_x, opening_y = x_of(0), y_of(base.timeline.opening_fils)
    base_low_x, base_low_y = x_of(base.timeline.lowest_day), y_of(base.lowest_fils)
    late_low_x, late_low_y = x_of(late.timeline.lowest_day), y_of(late.lowest_fils)
    first_neg_day = (
        (late.first_negative_date - start).days if late.first_negative_date else None
    )
    neg_x = x_of(first_neg_day) if first_neg_day is not None else None
    neg_y = y_of(0)
    invoice_day = (demo_case.LARGE_INVOICE_DUE_DATE - start).days
    invoice_x = x_of(invoice_day)

    annotations = [
        annotate(opening_x, opening_y, f"Opening {_aed(base.timeline.opening_fils)}",
                 dy=-14, size=12.5),
        annotate(base_low_x, base_low_y, f"Base low {_aed(base.lowest_fils)}",
                 anchor="end", dx=-8, dy=20, size=12),
        annotate(late_low_x, late_low_y, f"Late low {_aed(late.lowest_fils)}",
                 anchor="start", dx=8, dy=20, size=12, color="#93C5FD"),
        annotate(invoice_x, 30.0,
                 f"AED 96,000.00 due {demo_case.LARGE_INVOICE_DUE_DATE.isoformat()}",
                 dx=6, dy=16, color="#93C5FD", size=11.5),
    ]
    if neg_x is not None:
        annotations.append(
            annotate(neg_x, neg_y, f"First negative {late.first_negative_date.isoformat()}",
                     dx=8, dy=-12, size=11.5, color="#ffb3b3")
        )

    return f"""<svg class="chart" viewBox="0 0 900 340"
      role="img" aria-label="Cash balance over 90 days. Base case stays above the floor. Late case first goes negative on {late.first_negative_date.isoformat() if late.first_negative_date else 'never'} and bottoms at {_aed(late.lowest_fils)}.">
  <defs>
    <linearGradient id="baseFill" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#ffffff" stop-opacity=".34"/>
      <stop offset="1" stop-color="#ffffff" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <g class="chart-grid">{''.join(grid_rows)}</g>
  <line class="chart-floor" x1="64" y1="{floor_y:.1f}" x2="884" y2="{floor_y:.1f}"/>
  <line class="chart-invoice" x1="{invoice_x:.1f}" y1="30" x2="{invoice_x:.1f}" y2="300"/>
  <path class="chart-fill" d="{fill_d}"/>
  <path class="chart-base" pathLength="1" d="{base_d}"/>
  <path class="chart-late" pathLength="1" d="{late_d}"/>
  <path class="chart-early" pathLength="1" d="{early_d}"/>
  <circle class="chart-dot" cx="{opening_x:.1f}" cy="{opening_y:.1f}" r="4"/>
  <circle class="chart-dot" cx="{base_low_x:.1f}" cy="{base_low_y:.1f}" r="4"/>
  <circle class="chart-dot" cx="{late_low_x:.1f}" cy="{late_low_y:.1f}" r="4"/>
  {''.join(annotations)}
  <g class="chart-axis">{''.join(axis)}</g>
  <rect class="chart-hit" x="64" y="30" width="820" height="270" fill="transparent"/>
</svg>"""


def _checkpoints(late: demo_case.DemoResult) -> str:
    """Six dated checkpoints, each with the late-case closing on that day."""
    start = demo_case.START_DATE
    by_day = {item.day: item.closing_fils for item in late.timeline.days}
    marks = [
        (0, "Opening"),
        ((demo_case.EARLY_PAYMENT_DATE - start).days, "Early payment offered"),
        ((demo_case.LARGE_INVOICE_DUE_DATE - start).days, "Invoice due"),
        ((late.first_negative_date - start).days if late.first_negative_date else None,
         "First negative"),
        ((late.lowest_date - start).days, "Lowest point"),
        (demo_case.HORIZON_DAYS, "Horizon end"),
    ]
    cards = []
    for day, label in marks:
        if day is None:
            cards.append(
                f'<div class="checkpoint"><span class="cp-label">{label}</span>'
                '<span class="cp-value">No negative day</span></div>'
            )
            continue
        iso = (start + timedelta(days=day)).isoformat()
        value = by_day.get(day)
        if value is None:
            cards.append(
                f'<div class="checkpoint"><span class="cp-label">{_short_date(iso)} · {label}</span>'
                '<span class="cp-value"><span class="gap-mark">Gap</span> not a zero</span></div>'
            )
        else:
            cards.append(
                f'<div class="checkpoint"><span class="cp-label">{_short_date(iso)} · {label}</span>'
                f'<span class="cp-value{" negative" if value < 0 else ""}">{_aed(value)}</span></div>'
            )
    return "".join(cards)


def _action_card(action: dict[str, Any], *, decide: bool = True) -> str:
    """One pending action with cost, receipt and deadline."""
    action_id = str(action.get("action_id") or "")
    cost = int(action.get("cost_fils") or 0)
    receipt = int(action.get("receipt_fils") or 0)
    deadline = "8 Jan 2027"
    if action_id == "offer_early_payment_2pct":
        when = "15 Jan 2027"
        kicker = "Pending 2 · Qa suggests"
    else:
        when = "6 Feb 2027"
        kicker = "Pending 1 · Qa suggests"
    title = str(action.get("title") or "Pending action")
    return (
        '<article class="action-card" data-action-id="'
        f'{_esc(action_id)}">'
        '<div class="action-main">'
        f'<p class="eyebrow">{kicker}</p>'
        f'<h3>{_esc(title)}</h3>'
        f'<p class="action-meta">Cost {_aed(cost)} · receipt {_aed(receipt)} on {_esc(when)}'
        f' · decision by {deadline}</p>'
        "</div>"
        '<div class="action-side">'
        f'<button type="button" class="btn ghost" data-open-pack="{_esc(action_id)}">'
        "Open the pack</button>"
        + (
            '<div class="action-decide">'
            f'<button type="button" class="btn primary" data-approve="{_esc(action_id)}" disabled>'
            "Approve</button>"
            f'<button type="button" class="btn ghost" data-reject="{_esc(action_id)}" disabled>'
            "Reject</button>"
            "</div>"
            if decide
            else ""
        )
        + "</div>"
        "</article>"
    )


def _actions_html(*, decide: bool = True) -> str:
    actions = mcp_server.list_actions().get("actions", [])
    by_id = {str(a.get("action_id")): a for a in actions}
    parts = []
    for action_id in ("confirm_payment_date", "offer_early_payment_2pct"):
        action = by_id.get(action_id)
        if action is None:
            continue
        parts.append(_action_card(action, decide=decide))
    return "".join(parts)


def _pack_summary(pack: dict[str, Any] | None, state: dict[str, Any] | None) -> str:
    if pack is None:
        return (
            '<div class="pack-summary">'
            "<div><p class=\"eyebrow\">Pack</p>"
            "<h4>No pack prepared yet</h4></div>"
            '<p class="pack-note">Qa prepares a pack when the owner asks for one. '
            "The two pending actions above are ready to be packed.</p>"
            "</div>"
        )
    figures = pack.get("figures") or {}
    action = figures.get("action") or {}
    status = portal_room.pack_status(state or {}, pack)
    content_hash = pack.get("content_hash") or ""
    return (
        '<div class="pack-summary">'
        "<div>"
        f'<p class="eyebrow">Pack {_esc(pack.get("pack_id") or "")}</p>'
        f"<h4>{_esc(action.get('title') or 'Director approval pack')}</h4>"
        f'<p class="pack-meta">Status <span class="chip">{_esc(status)}</span> · '
        f"Prepared by {_esc(pack.get('author') or 'Qa agent')}"
        f"{' · ' + _esc(str(pack.get('created_at') or '')) if pack.get('created_at') else ''}"
        "</p>"
        "</div>"
        f'<p class="hash">Content hash <code>{_esc(content_hash)}</code></p>'
        "</div>"
    )


def _pack_detail(pack: dict[str, Any] | None, state: dict[str, Any] | None) -> str:
    """The full pack behind the tap: effect, figures, draft, hash, audit."""
    if pack is None:
        return (
            '<div class="pack-detail">'
            "<h4>No pack prepared yet</h4>"
            "<p class=\"effect\">Ask Qa to prepare the pack for a pending action. "
            "The pack and its content hash appear here, nothing is sent.</p>"
            "</div>"
        )
    figures = pack.get("figures") or {}
    action = figures.get("action") or {}
    assumptions = pack.get("assumptions") or []
    draft = pack.get("draft") or ""
    content_hash = pack.get("content_hash") or ""
    author = pack.get("author") or pack.get("author_email") or "Qa agent"
    created_at = pack.get("created_at") or ""
    base_lowest = int(figures.get("base_lowest_fils") or 0)
    base_lowest_date = str(figures.get("base_lowest_date") or "")
    late_lowest = int(figures.get("late_lowest_fils") or 0)
    late_negative = str(figures.get("late_first_negative_date") or "none")
    invoice_gross = int(figures.get("invoice_gross_fils") or 0)
    invoice_net = int(figures.get("invoice_net_fils") or 0)
    invoice_vat = int(figures.get("invoice_vat_fils") or 0)
    assumption_items = "".join(f"<li>{_esc(item)}</li>" for item in assumptions)
    audit: list[str] = []
    if created_at:
        audit.append(f"Prepared {_esc(str(created_at))} by {_esc(author)}.")
    if state:
        if state.get("approvals"):
            audit.append("Approved by the director (simulated).")
        if state.get("rejections"):
            audit.append("Rejected by the director (simulated).")
        if state.get("sends"):
            audit.append("Send recorded (simulated).")
    if not audit:
        audit.append("No approval, rejection or send recorded.")
    audit_items = "".join(f"<li>{item}</li>" for item in audit)
    return (
        '<div class="pack-detail">'
        f"<h4>{_esc(action.get('title') or 'Director approval pack')}</h4>"
        "<h5>What the action does</h5>"
        f"<p class=\"effect\">{_esc(action.get('effect') or '')}</p>"
        "<dl class=\"figures\">"
        f"<div><dt>Cost</dt><dd>{_esc(action.get('cost') or 'AED 0.00')}</dd></div>"
        f"<div><dt>Receipt</dt><dd>{_esc(action.get('receipt') or 'AED 0.00')}</dd></div>"
        f"<div><dt>Base case lowest</dt><dd>{_aed(base_lowest)} on {_esc(base_lowest_date)}</dd></div>"
        f"<div><dt>Late case lowest</dt><dd>{_aed(late_lowest)}</dd></div>"
        f"<div><dt>Late case first negative</dt><dd>{_esc(late_negative)}</dd></div>"
        f"<div><dt>Invoice gross</dt><dd>{_aed(invoice_gross)}</dd></div>"
        f"<div><dt>Invoice net / VAT</dt><dd>{_aed(invoice_net)} / {_aed(invoice_vat)}</dd></div>"
        "</dl>"
        "<h5>Simulated send draft</h5>"
        f'<p class="draft">{_esc(draft)}</p>'
        "<h5>Assumptions</h5>"
        f"<ul class=\"assumptions\">{assumption_items}</ul>"
        "<h5>Content hash and audit trail</h5>"
        f'<p class="hash"><code>{_esc(content_hash)}</code></p>'
        f"<ol class=\"audit\">{audit_items}</ol>"
        "</div>"
    )


def _assumptions_html(pack: dict[str, Any] | None) -> str:
    """The pack assumptions, or the sample assumptions when no pack is loaded."""
    if pack is not None and pack.get("assumptions"):
        items = "".join(f"<li>{_esc(item)}</li>" for item in pack["assumptions"])
    else:
        items = "".join(
            f"<li>{_esc(item)}</li>"
            for item in (
                "Invented sample data only.",
                "Director discount cap is 2 percent.",
                "Nothing is sent for real. Sending is simulated after approval.",
                "Invoice AR-LARGE is shown VAT-inclusive at the default 5 percent UAE rate.",
                "Confirming a date gives early warning only and prevents no shortfall by itself.",
            )
        )
    return f"<ul class=\"assumptions\">{items}</ul>"


def _ledger_table(rows: list[dict[str, Any]]) -> str:
    body = []
    for row in rows:
        amount = int(row["amount_fils"])
        direction = "In" if amount > 0 else "Out"
        body.append(
            "<tr"
            f' data-date="{_esc(row["date"])}"'
            f' data-type="{_esc(row["type"])}"'
            f' data-amount="{amount}"'
            f' data-direction="{row["direction"]}">'
            f'<td data-label="Date">{_esc(_short_date(row["date"]))}</td>'
            f'<td data-label="Description">{_esc(row["label"])}</td>'
            f'<td data-label="Direction"><span class="dir {row["direction"]}">{direction}</span></td>'
            f'<td data-label="Amount" class="num">{_aed(amount)}</td>'
            f'<td data-label="Source"><button type="button" class="link-btn" '
            f'data-source="{_esc(row["source_id"])}">{_esc(row["source_id"])}</button></td>'
            f'<td data-label="Running" class="num">{_aed(int(row["running_fils"]))}</td>'
            "</tr>"
        )
    return (
        '<div class="ledger-table-wrap">'
        "<table class=\"ledger\">"
        "<thead><tr>"
        '<th scope="col">Date</th><th scope="col">Description</th>'
        '<th scope="col">Direction</th><th scope="col" class="num">Amount</th>'
        '<th scope="col">Source</th><th scope="col" class="num">Running</th>'
        "</tr></thead>"
        f"<tbody>{''.join(body)}</tbody>"
        "<tfoot>"
        "<tr><td colspan=\"3\">Total inflows</td><td class=\"num\">"
        f"{_aed(demo_case.demo_flow_totals('base')['inflows_fils'])}</td>"
        "<td colspan=\"2\"></td></tr>"
        "<tr><td colspan=\"3\">Total outflows</td><td class=\"num\">"
        f"{_aed(demo_case.demo_flow_totals('base')['outflows_fils'])}</td>"
        "<td colspan=\"2\"></td></tr>"
        "<tr><td colspan=\"3\">Closing at day 90</td><td class=\"num\">"
        f"{_aed(demo_case.demo_flow_totals('base')['closing_fils'])}</td>"
        "<td colspan=\"2\"></td></tr>"
        "</tfoot>"
        "</table>"
        "</div>"
    )


def _week_block(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return '<div class="empty-line">Nothing recorded yet this week.</div>'
    items = []
    net = 0
    for row in rows:
        amount = int(row["amount_fils"])
        net += amount
        items.append(
            "<div class=\"week-row\">"
            f"<span class=\"wk-date\">{_esc(_short_date(row['date']))}</span>"
            f"<span class=\"wk-label\">{_esc(row['label'])}</span>"
            f"<span class=\"wk-amt{' positive' if amount > 0 else ' negative'}\">{_aed(amount)}</span>"
            "</div>"
        )
    return (
        '<div class="week-list">' + "".join(items) + "</div>"
        f'<p class="week-net">Net this week <strong>{_aed(net)}</strong>'
        f" · {len(rows)} dated row{'s' if len(rows) != 1 else ''}</p>"
    )


def _context(
    *,
    signed_in: bool,
    csrf: str,
    view: str,
    period: int,
    state: str,
) -> dict[str, str]:
    base = demo_case.demo_flow_totals("base")
    late = demo_case.demo_flow_totals("large_invoice_30_days_late")
    early = demo_case.demo_flow_totals("early_payment_2_percent")
    base_timeline = demo_case.build_demo_timeline("base")
    late_timeline = demo_case.build_demo_timeline("large_invoice_30_days_late")
    early_timeline = demo_case.build_demo_timeline("early_payment_2_percent")
    pack, state_obj = _latest_pack()
    rows = _ledger_rows()
    week = _week_block(_week_rows(rows))
    series = {
        "base": [[item.day, int(item.closing_fils)] for item in base_timeline.timeline.days],
        "late_30": [[item.day, int(item.closing_fils)] for item in late_timeline.timeline.days],
        "early_2": [[item.day, int(item.closing_fils)] for item in early_timeline.timeline.days],
    }
    events = [
        {
            "date": row["date"],
            "label": row["label"],
            "amount_fils": row["amount_fils"],
            "source_id": row["source_id"],
            "type": row["type"],
        }
        for row in rows
    ]
    if pack and pack.get("created_at"):
        as_of_label = f"As of {str(pack['created_at'])} (sample pack prepared)"
        as_of_iso = str(pack["created_at"])
    else:
        as_of_label = "As of 23 Dec 2026 (sample opening)"
        as_of_iso = "2026-12-23T00:00:00+00:00"
    return {
        "PAGE_TITLE": "Qafloor demo — three questions, one cash room",
        "VOICE_WIDGET": voice_ui.widget_html(csrf, signed_in=signed_in,
                                                readonly=not signed_in),
        "AUTH": _auth(signed_in, csrf),
        "WORKSPACE_NAV": _workspace_nav(signed_in),
        "DECISION_LEAD": _decision_lead(),
        "SAMPLE_PILL": (
            "SAMPLE DATA · SIGNED IN · READ ONLY"
            if signed_in
            else "SAMPLE READ ONLY. No login."
        ),
        "AS_OF": as_of_label,
        "AS_OF_ISO": as_of_iso,
        "DATA_TAG": "Sample data · simulated sending · no money has moved",
        "OPENING": _aed(demo_case.OPENING_FILS),
        "OPENING_DATE": _short_date(demo_case.START_DATE),
        "INFLOWS": _aed(int(base["inflows_fils"])),
        "OUTFLOWS": _aed(int(base["outflows_fils"])),
        "CLOSING": _aed(int(base["closing_fils"])),
        "BASE_LOW": _aed(int(base["lowest_fils"])),
        "BASE_LOW_DATE": _short_date(base["lowest_date"]),
        "LATE_LOW": _aed(int(late["lowest_fils"])),
        "LATE_LOW_DATE": _short_date(late["lowest_date"]),
        "LATE_FIRST_NEG": _short_date(late["first_negative_date"])
        if late["first_negative_date"]
        else "No negative day",
        "EARLY_LOW": _aed(int(early["lowest_fils"])),
        "EARLY_CLOSING": _aed(int(early["closing_fils"])),
        "EARLY_COST": _aed(192000),
        "EARLY_RECEIPT": _aed(9408000),
        "ACTIONS": _actions_html(decide=False),
        "ACTIONS_FULL": _actions_html(decide=True),
        "PACK_SUMMARY": _pack_summary(pack, state_obj),
        "PACK_DETAIL": _pack_detail(pack, state_obj),
        "LEDGER_TABLE": _ledger_table(rows),
        "LEDGER_ROWS_JSON": json.dumps(
            {"events": events, "series": series}, separators=(",", ":"), ensure_ascii=False
        ),
        "WEEK_BLOCK": week,
        "WEEK_LABEL": "23\u201329 Dec 2026",
        "WEEK_COUNT": str(len(_week_rows(rows))),
        "WEEK_PLURAL": "s" if len(_week_rows(rows)) != 1 else "",
        "CHECKPOINTS": _checkpoints(late_timeline),
        "ASSUMPTIONS": _assumptions_html(pack),
        "CHART_SVG": _chart_svg(base_timeline, late_timeline, early_timeline),
        "VIEW": _esc(view),
        "PERIOD": str(period),
        "STATE": _esc(state),
    }


def _latest_pack() -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The newest sample pack and its state, read only."""
    try:
        state = mcp_server.load_state(mcp_server.env_session_key())
    except Exception:
        return None, None
    if not state:
        return None, None
    packs = state.get("packs") or {}
    if not packs:
        return None, state
    pack = list(packs.values())[-1]
    return pack, state


def _workspace_nav(signed_in: bool) -> str:
    """The signed-in workspace links, after the four sample views.

    Every link is a real route the app serves. Anonymous visitors get none of
    them, so the public /demo stays link-free.
    """
    if not signed_in:
        return ""
    return (
        '<div class="nav-group" role="group" aria-label="Workspace">'
        '<p class="nav-group-label">Workspace</p>'
        '<a href="/room/agent"><svg class="ic" aria-hidden="true">'
        '<use href="#i-agent"/></svg><span>Agent</span></a>'
        '<a href="/chat"><svg class="ic" aria-hidden="true">'
        '<use href="#i-chat"/></svg><span>Chat</span></a>'
        '<a href="/portal"><svg class="ic" aria-hidden="true">'
        '<use href="#i-shield"/></svg><span>Approval room</span></a>'
        '<a href="/history"><svg class="ic" aria-hidden="true">'
        '<use href="#i-history"/></svg><span>History</span></a>'
        '<a href="/settings"><svg class="ic" aria-hidden="true">'
        '<use href="#i-settings"/></svg><span>Settings</span></a>'
        "</div>"
    )


def _decision_lead() -> str:
    """One mobile summary line for the decision that is waiting.

    Built from the same sample actions as the cards on the page, so the lead
    and the cards cannot drift apart.
    """
    try:
        actions = mcp_server.list_actions().get("actions", [])
    except Exception:
        return "Two pending actions from Qa. Open the approval pack to see each one."
    by_id = {str(a.get("action_id")): a for a in actions}
    confirm = by_id.get("confirm_payment_date")
    offer = by_id.get("offer_early_payment_2pct")
    parts = []
    if confirm is not None:
        receipt = int(confirm.get("receipt_fils") or 0)
        parts.append(f"Confirm the {_aed(receipt)} invoice payment date by 8 Jan 2027")
    if offer is not None:
        cost = int(offer.get("cost_fils") or 0)
        receipt = int(offer.get("receipt_fils") or 0)
        parts.append(
            f"offer 2 percent early payment on 15 Jan 2027 (cost {_aed(cost)}, "
            f"brings in {_aed(receipt)})"
        )
    if not parts:
        return "Two pending actions from Qa. Open the approval pack to see each one."
    if len(parts) == 1:
        return parts[0] + "."
    return parts[0] + ", or " + parts[1] + "."


def _auth(signed_in: bool, csrf: str) -> str:
    if signed_in:
        return (
            '<form method="post" action="/logout" class="auth-form">'
            f'<input type="hidden" name="csrf_token" value="{_esc(csrf)}">'
            '<button class="auth-btn" type="submit">Sign out</button></form>'
        )
    return '<a class="auth-btn" href="/login">Sign in</a>'


def render_demo_page(
    *,
    signed_in: bool = False,
    csrf: str = "",
    view: str = "overview",
    period: int = 7,
    state: str = "ready",
) -> str:
    """Render the read-only Qafloor demo dashboard.

    ``view`` is one of the four views, ``period`` is 7, 30 or 90 days and
    ``state`` is one of ready, loading, empty, error or stale. Unknown values
    fall back to the defaults so a bad query string never breaks the page.
    """
    if view not in _VIEWS:
        view = "overview"
    if period not in _PERIODS:
        period = 7
    if state not in _STATES:
        state = "ready"
    try:
        template = TEMPLATE_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError("demo dashboard template is missing") from exc
    values = _context(
        signed_in=signed_in,
        csrf=csrf,
        view=view,
        period=period,
        state=state,
    )
    page = template
    for key, value in values.items():
        page = page.replace("{{" + key + "}}", value)
    # Every block starts ready; a forced state switches every block to it.
    if state != "ready":
        page = page.replace('data-ds="ready"', f'data-ds="{state}"')
    leftover = re.findall(r"\{\{[A-Z0-9_]+\}\}", page)
    if leftover:
        raise ValueError(f"unresolved demo page tokens: {sorted(set(leftover))}")
    return page