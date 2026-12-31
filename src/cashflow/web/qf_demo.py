"""Read-only Qafloor demo dashboard served at /demo and the demo tenant's /room.

Every figure comes from ``cashflow.demo_case`` (the dated ledger and the
timeline engine) or from the sample director pack held in the MCP state. The
page is rendered server-side so the figures are in the HTML, and a GET never
writes a chat record. The page is deliberately read only: it has no approve,
reject, reset or send controls.
"""

from __future__ import annotations

import html
import re
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from cashflow import demo_case, mcp_server, qa_chat
from cashflow.web import room as portal_room

DASHBOARD_DIR = (
    Path(__file__).resolve().parent / "static" / "qafloor-dashboard" / "aurora-demo"
)
TEMPLATE_PATH = DASHBOARD_DIR / "index.html"
STORM_URL = "/static/qafloor-dashboard/aurora-demo/assets/storm-background.jpg"

_MINUS = "-"
_CHART_WIDTH = 900.0
_CHART_HEIGHT = 340.0
_CHART_LEFT = 64.0
_CHART_RIGHT = 884.0
_CHART_TOP = 30.0
_CHART_BOTTOM = 300.0
_FLOOR_Y = 190.0


def _aed(fils: int) -> str:
    """AED with two decimals, ASCII minus for negatives."""
    return f"AED {Decimal(int(fils)) / 100:,.2f}"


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


def _chart_points(result: demo_case.DemoResult, top: int, bottom: int) -> list[tuple[float, float]]:
    """Daily closing balances mapped onto the shared chart box."""
    points: list[tuple[float, float]] = []
    span = top - bottom if top != bottom else 1
    for item in result.timeline.days:
        x = _CHART_LEFT + (item.day / demo_case.HORIZON_DAYS) * (
            _CHART_RIGHT - _CHART_LEFT
        )
        y = _CHART_BOTTOM - (item.closing_fils - bottom) / span * (
            _CHART_BOTTOM - _CHART_TOP
        )
        points.append((x, y))
    return points


def _path(points: list[tuple[float, float]]) -> str:
    return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in points)


def _chart_svg(base: demo_case.DemoResult, late: demo_case.DemoResult) -> str:
    """The base and late-payment curves on one axis, with the floor at AED 0."""
    top = max(
        base.timeline.opening_fils, late.timeline.opening_fils
    ) + 1_000_000
    bottom = min(base.lowest_fils, late.lowest_fils) - 1_000_000
    base_points = _chart_points(base, top, bottom)
    late_points = _chart_points(late, top, bottom)
    base_d = _path(base_points)
    late_d = _path(late_points)
    fill_d = f"{base_d} L{_CHART_RIGHT:.1f},{_CHART_BOTTOM:.1f} L{_CHART_LEFT:.1f},{_CHART_BOTTOM:.1f} Z"

    def y_of(fils: int) -> float:
        span = top - bottom if top != bottom else 1
        return _CHART_BOTTOM - (fils - bottom) / span * (_CHART_BOTTOM - _CHART_TOP)

    def x_of(day: int) -> float:
        return _CHART_LEFT + (day / demo_case.HORIZON_DAYS) * (
            _CHART_RIGHT - _CHART_LEFT
        )

    floor_y = y_of(0)
    # Five horizontal grid lines across the value range.
    grid_rows = []
    for index in range(5):
        value = top - (top - bottom) * index / 4
        yy = _CHART_BOTTOM - (value - bottom) / (top - bottom) * (
            _CHART_BOTTOM - _CHART_TOP
        )
        grid_rows.append(
            f'<line x1="{_CHART_LEFT:.1f}" y1="{yy:.1f}" x2="{_CHART_RIGHT:.1f}" '
            f'y2="{yy:.1f}"/>'
            f'<text x="8" y="{yy + 4:.1f}">{_compact_aed(int(round(value)))}</text>'
        )

    start = demo_case.START_DATE
    end = start + timedelta(days=demo_case.HORIZON_DAYS)
    axis_dates = [
        (0, start.strftime("%d %b"), "start"),
        (29, (start + timedelta(days=29)).strftime("%d %b"), "mid"),
        (72, (start + timedelta(days=72)).strftime("%d %b"), "mid"),
        (90, end.strftime("%d %b"), "end"),
    ]
    axis = []
    for day, label, anchor in axis_dates:
        x = x_of(day)
        if anchor == "start":
            text_anchor, dx = "start", 0
        elif anchor == "end":
            text_anchor, dx = "end", 0
        else:
            text_anchor, dx = "middle", 0
        axis.append(
            f'<text x="{x + dx:.1f}" y="322" text-anchor="{text_anchor}">{label}</text>'
        )

    def annotate(x: float, y: float, text: str, *, anchor: str = "start",
                 color: str = "#ffffff", dx: float = 8, dy: float = -10,
                 size: float = 12) -> str:
        return (
            f'<text x="{x + dx:.1f}" y="{y + dy:.1f}" text-anchor="{anchor}" '
            f'fill="{color}" font-size="{size}">{html.escape(text)}</text>'
        )

    # Opening balance, base low, late low, first negative and invoice date.
    opening_x, opening_y = x_of(0), y_of(base.timeline.opening_fils)
    base_low_day = base.timeline.lowest_day
    base_low_x, base_low_y = x_of(base_low_day), y_of(base.lowest_fils)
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
                 anchor="start", dx=8, dy=20, size=12, color="#9dffc6"),
        annotate(invoice_x, _CHART_TOP, f"AED 96,000.00 due {demo_case.LARGE_INVOICE_DUE_DATE.isoformat()}",
                 dx=6, dy=16, color="#9dffc6", size=11.5),
    ]
    if neg_x is not None:
        annotations.append(
            annotate(neg_x, neg_y, f"First negative {late.first_negative_date.isoformat()}",
                     dx=8, dy=-12, size=11.5, color="#ffb3b3")
        )

    return f"""<svg class="chart" viewBox="0 0 {_CHART_WIDTH:.0f} {_CHART_HEIGHT:.0f}"
      role="img" aria-label="Cash balance over 90 days. Base case stays above the floor. Late case first goes negative on {late.first_negative_date.isoformat() if late.first_negative_date else 'never'} and bottoms at {_aed(late.lowest_fils)}.">
  <defs>
    <linearGradient id="baseFill" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#ffffff" stop-opacity=".34"/>
      <stop offset="1" stop-color="#ffffff" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <g class="chart-grid">
    {''.join(grid_rows)}
  </g>
  <line class="chart-floor" x1="{_CHART_LEFT:.1f}" y1="{floor_y:.1f}" x2="{_CHART_RIGHT:.1f}" y2="{floor_y:.1f}"/>
  <line class="chart-invoice" x1="{invoice_x:.1f}" y1="{_CHART_TOP:.1f}" x2="{invoice_x:.1f}" y2="{_CHART_BOTTOM:.1f}"/>
  <path class="chart-fill" d="{fill_d}"/>
  <path class="chart-base" pathLength="1" d="{base_d}"/>
  <path class="chart-late" pathLength="1" d="{late_d}"/>
  <circle class="chart-dot" cx="{opening_x:.1f}" cy="{opening_y:.1f}" r="4"/>
  <circle class="chart-dot" cx="{base_low_x:.1f}" cy="{base_low_y:.1f}" r="4"/>
  <circle class="chart-dot" cx="{late_low_x:.1f}" cy="{late_low_y:.1f}" r="4"/>
  {''.join(annotations)}
  <g class="chart-axis">{''.join(axis)}</g>
</svg>"""


def _metrics(base: dict[str, Any]) -> str:
    return f"""
      <article class="metric">
        <p class="label">Cash position</p>
        <p class="value">{_aed(base['opening_fils'])}</p>
        <p class="sub">Opening balance on {demo_case.START_DATE.isoformat()}</p>
      </article>
      <article class="metric">
        <p class="label">Expected inflows</p>
        <p class="value positive">{_aed(base['inflows_fils'])}</p>
        <p class="sub">Sample receipts and the AED 96,000.00 invoice</p>
      </article>
      <article class="metric">
        <p class="label">Expected outflows</p>
        <p class="value negative">{_aed(base['outflows_fils'])}</p>
        <p class="sub">Payroll, rent, VAT and suppliers in the sample ledger</p>
      </article>
      <article class="metric">
        <p class="label">Lowest point</p>
        <p class="value">{_aed(base['lowest_fils'])}</p>
        <p class="sub">Base case on {base['lowest_date']}</p>
      </article>"""


def _scenarios(base: dict[str, Any], late: dict[str, Any]) -> str:
    return f"""
      <div class="scenario">
        <p class="label">Base case</p>
        <p class="value">{_aed(base['closing_fils'])}</p>
        <p class="sub">Closing at day 90, {(demo_case.START_DATE + timedelta(days=demo_case.HORIZON_DAYS)).isoformat()}. Never negative.</p>
      </div>
      <div class="scenario">
        <p class="label">Late case · 30 days</p>
        <p class="value negative">{_aed(late['lowest_fils'])}</p>
        <p class="sub">First negative {late['first_negative_date']} if the AED 96,000.00 invoice is 30 days late.</p>
      </div>"""


def _approvals(pack: dict[str, Any] | None, state: dict[str, Any] | None) -> str:
    if pack is None:
        return """
      <article class="panel approval-panel">
        <div class="approval-head">
          <div>
            <p class="eyebrow">Director approval</p>
            <h4>No pack prepared yet</h4>
          </div>
          <span class="readonly-badge">Read only</span>
        </div>
        <p class="effect">The sample forecast is live from the verified demo case. Approval is not available in this read-only page. Director approval stays behind login.</p>
      </article>"""

    figures = pack.get("figures") or {}
    action = figures.get("action") or {}
    status = portal_room.pack_status(state or {}, pack)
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
    return f"""
      <article class="panel approval-panel">
        <div class="approval-head">
          <div>
            <p class="eyebrow">Pack {_esc(pack.get('pack_id') or '')}</p>
            <h4>{_esc(action.get('title') or 'Director approval pack')}</h4>
            <p class="approval-meta">Status <span class="chip">{_esc(status)}</span> · Prepared by {_esc(author)}{' · ' + _esc(created_at) if created_at else ''}</p>
          </div>
          <span class="readonly-badge">Read only</span>
        </div>
        <div class="approval-grid">
          <div class="approval-main">
            <h5>What the action does</h5>
            <p class="effect">{_esc(action.get('effect') or '')}</p>
            <dl class="figures">
              <div><dt>Cost</dt><dd>{_esc(action.get('cost') or 'AED 0.00')}</dd></div>
              <div><dt>Base case lowest</dt><dd>{_aed(base_lowest)} on {_esc(base_lowest_date)}</dd></div>
              <div><dt>Late case lowest</dt><dd>{_aed(late_lowest)}</dd></div>
              <div><dt>Late case first negative</dt><dd>{_esc(late_negative)}</dd></div>
              <div><dt>Invoice gross</dt><dd>{_aed(invoice_gross)}</dd></div>
              <div><dt>Invoice net / VAT</dt><dd>{_aed(invoice_net)} / {_aed(invoice_vat)}</dd></div>
              <div><dt>Director discount cap</dt><dd>2 percent</dd></div>
            </dl>
          </div>
          <div class="approval-side">
            <h5>Simulated send draft</h5>
            <p class="draft">{_esc(draft)}</p>
            <h5>Assumptions</h5>
            <ul class="assumptions">{assumption_items}</ul>
            <p class="hash">Content hash <code>{_esc(content_hash)}</code></p>
          </div>
        </div>
        <p class="readonly-note">Read only. Nothing here can approve, reject, reset or send. No money has moved. Sending is simulated after approval.</p>
      </article>"""


def _ledger_table(base: dict[str, Any]) -> str:
    rows = []
    for row in base["events"]:
        amount = int(row["amount_fils"])
        direction = "In" if amount > 0 else "Out"
        rows.append(
            "<tr>"
            f"<td class=\"mono\">{_esc(row['date'])}</td>"
            f"<td>{_esc(row['label'])}</td>"
            f"<td class=\"dir {direction.lower()}\">{direction}</td>"
            f"<td class=\"num\">{_aed(amount)}</td>"
            "</tr>"
        )
    return f"""
      <div class="ledger-scroll">
        <table class="ledger">
          <thead><tr><th scope="col">Date</th><th scope="col">Description</th><th scope="col">Direction</th><th scope="col" class="num">Amount</th></tr></thead>
          <tbody>{''.join(rows)}</tbody>
          <tfoot>
            <tr><td colspan="3">Total inflows</td><td class="num">{_aed(base['inflows_fils'])}</td></tr>
            <tr><td colspan="3">Total outflows</td><td class="num">{_aed(base['outflows_fils'])}</td></tr>
            <tr><td colspan="3">Closing at day 90</td><td class="num">{_aed(base['closing_fils'])}</td></tr>
          </tfoot>
        </table>
      </div>"""


def _agent_nav(signed_in: bool) -> str:
    """The Agent tab on the demo sidebar. The public /demo has no session and
    no link to a signed-in page, so it stays clean."""
    if not signed_in:
        return ""
    return (
        '<a href="/room/agent"><svg class="ic" aria-hidden="true">'
        '<use href="#i-agent"/></svg><span>Agent</span></a>'
    )


def _auth(signed_in: bool, csrf: str) -> str:
    if signed_in:
        return (
            '<form method="post" action="/logout" class="auth-form">'
            f'<input type="hidden" name="csrf_token" value="{_esc(csrf)}">'
            '<button class="auth-btn" type="submit">Sign out</button></form>'
        )
    return '<a class="auth-btn" href="/login">Sign in</a>'


def _context(*, signed_in: bool, csrf: str) -> dict[str, str]:
    base = demo_case.demo_flow_totals("base")
    late = demo_case.demo_flow_totals("large_invoice_30_days_late")
    base_timeline = demo_case.build_demo_timeline("base")
    late_timeline = demo_case.build_demo_timeline("large_invoice_30_days_late")
    pack, state = _latest_pack()
    return {
        "PAGE_TITLE": "Qafloor demo — cash forecast and director approvals",
        "AUTH": _auth(signed_in, csrf),
        "AGENT_NAV": _agent_nav(signed_in),
        "METRICS": _metrics(base),
        "SCENARIOS": _scenarios(base, late),
        "CHART_SVG": _chart_svg(base_timeline, late_timeline),
        "APPROVALS": _approvals(pack, state),
        "LEDGER_TABLE": _ledger_table(base),
        "OPENING": _aed(base["opening_fils"]),
        "OPENING_DATE": demo_case.START_DATE.isoformat(),
        "INFLOWS": _aed(base["inflows_fils"]),
        "OUTFLOWS": _aed(base["outflows_fils"]),
        "CLOSING": _aed(base["closing_fils"]),
        "LOWEST": _aed(base["lowest_fils"]),
        "LOWEST_DATE": base["lowest_date"],
        "LATE_LOWEST": _aed(late["lowest_fils"]),
        "LATE_FIRST_NEGATIVE": late["first_negative_date"] or "never",
    }


def render_demo_page(*, signed_in: bool = False, csrf: str = "") -> str:
    """Render the read-only Qafloor demo dashboard."""
    try:
        template = TEMPLATE_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError("demo dashboard template is missing") from exc
    values = _context(signed_in=signed_in, csrf=csrf)
    page = template
    for key, value in values.items():
        page = page.replace("{{" + key + "}}", value)
    page = page.replace(
        'url("./assets/storm-background.jpg")', f'url("{STORM_URL}")'
    )
    leftover = re.findall(r"\{\{[A-Z0-9_]+\}\}", page)
    if leftover:
        raise ValueError(f"unresolved demo page tokens: {sorted(set(leftover))}")
    return page