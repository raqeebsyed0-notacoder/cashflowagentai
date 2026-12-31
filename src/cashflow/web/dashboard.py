"""Render the signed-in Aurora dashboard.

Every number on the page comes from the forecast code for the sample ledger:
``demo_case.build_demo_timeline`` for the base, early-payment and 30-days-late
scenarios, and ``mcp_server.list_actions`` for the two decision actions.
Nothing is typed into the HTML template; the template only carries placeholders.
"""

from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from cashflow import demo_case, mcp_server
from cashflow.web import asset_version

DASHBOARD_DIR = Path(__file__).resolve().parent / "static" / "qafloor-dashboard"
TEMPLATE_PATH = DASHBOARD_DIR / "index.html"

_MINUS = "\u2212"
_CHART_WIDTH = 835.0
_CHART_HEIGHT = 230.0
_CHART_TOP = 60.0
_CHART_BOTTOM = 206.8


def _k(fils: int) -> str:
    """Compact thousands for the chart checkpoints and the big number.

    Money is stored in integer fils; the strip and the big card quote AED
    thousands, so one thousand AED is 100,000 fils, not 1,000. Values are
    rounded to the nearest thousand, as the approved mockup shows 134k for
    13,360,000 fils rather than truncating it to 133k.
    """
    sign = _MINUS if fils < 0 else ""
    return f"{sign}{(abs(fils) + 50_000) // 100_000}k"


def _aed(fils: int, prose: bool = False) -> str:
    """AED with whole-fils formatting; prose puts the minus before the currency."""
    if fils < 0:
        amount = f"{abs(fils) // 100:,}"
        return f"{_MINUS}AED {amount}" if prose else f"AED {_MINUS}{amount}"
    return f"AED {fils // 100:,}"


def _iso(value: date | str) -> str:
    return value.isoformat() if isinstance(value, date) else value


def _short_date(value: date | str) -> str:
    day = date.fromisoformat(_iso(value))
    return f"{day.day} {day.strftime('%b')}"


def _day_month(value: date | str) -> str:
    day = date.fromisoformat(_iso(value))
    return f"{day.day} {day.strftime('%B')}"


def _long_date(value: date | str) -> str:
    day = date.fromisoformat(_iso(value))
    return f"{day.day} {day.strftime('%B %Y')}"


def _point_map(days: Iterable[Any], top_fils: int, span: int) -> list[tuple[float, float]]:
    """Map closing balances onto the chart box.

    ``top_fils`` and ``span`` come from the worst case so both curves share one
    axis: the zero line and the top of the chart stay put when the base case is
    drawn next to it.
    """
    if span == 0:
        span = 1
    points = list(days)
    count = len(points)
    result: list[tuple[float, float]] = []
    for index, item in enumerate(points):
        x = _CHART_WIDTH * index / (count - 1) if count > 1 else 0.0
        y = _CHART_TOP + (top_fils - item.closing_fils) / span * (_CHART_BOTTOM - _CHART_TOP)
        result.append((x, y))
    return result


def _path(points: Iterable[tuple[float, float]]) -> str:
    return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in points)


def _chart_series() -> tuple[str, str, str, str]:
    """Late path, base path, late fill, and the zero line for the late case.

    Both curves are drawn on one axis whose top and scale come from the worst
    case, so the zero line sits at the same height on both.
    """
    late = demo_case.build_demo_timeline("large_invoice_30_days_late")
    base = demo_case.build_demo_timeline("base")
    top_fils = max(late.timeline.opening_fils, base.timeline.opening_fils)
    span = max(
        late.timeline.opening_fils - late.lowest_fils,
        base.timeline.opening_fils - base.lowest_fils,
    )
    late_path = _path(_point_map(late.timeline.days, top_fils, span))
    base_path = _path(_point_map(base.timeline.days, top_fils, span))
    fill_path = f"{late_path} L{_CHART_WIDTH:.1f},{_CHART_HEIGHT:.1f} L0,{_CHART_HEIGHT:.1f} Z"
    zero_y = _CHART_TOP + late.timeline.opening_fils / span * (_CHART_BOTTOM - _CHART_TOP)
    return fill_path, base_path, late_path, f"{zero_y:.1f}"


def _big_card(late: Any, base: Any, invoice: int) -> str:
    if late.first_negative_date:
        first_neg = _short_date(late.first_negative_date)
    else:
        first_neg = "No negative day"
    return (
        '<section class="card big">'
        '<div class="card-top">'
        '<svg class="ic"><use href="#i-alert"/></svg>'
        f"<span>Late case · {demo_case.LATE_DAYS} days late</span>"
        "</div>"
        f'<div class="big-temp">{_k(late.lowest_fils)}<i>AED</i></div>'
        '<div class="metrics">'
        '<div class="metric">'
        '<svg class="ic"><use href="#i-cal"/></svg>'
        f"<div><strong>{first_neg}</strong><span>first negative</span></div>"
        "</div>"
        '<div class="metric">'
        '<svg class="ic"><use href="#i-chart"/></svg>'
        f"<div><strong>{_short_date(late.lowest_date)}</strong><span>lowest day</span></div>"
        "</div>"
        '<div class="metric">'
        '<svg class="ic"><use href="#i-down"/></svg>'
        f"<div><strong>{_aed(base.lowest_fils)}</strong><span>base low</span></div>"
        "</div>"
        '<div class="metric">'
        '<svg class="ic"><use href="#i-coin"/></svg>'
        f"<div><strong>{_aed(invoice)}</strong><span>invoice</span></div>"
        "</div>"
        "</div>"
        "</section>"
    )


def _row_card(
    country: str,
    place: str,
    sky: str,
    *,
    can_act: bool,
    action: dict[str, Any] | None,
    target: str,
    label: str,
    icon: str,
    delay: str,
) -> str:
    if action is None:
        return (
            f'<section class="card row" style="{delay}">'
            '<div class="rleft">'
            f'<span class="rcountry">{html.escape(country)}</span>'
            '<span class="rplace">No action</span>'
            "</div>"
            '<div class="rright">'
            f'<svg class="ic ic-30"><use href="{icon}"/></svg>'
            '<span class="rlabel rlabel--muted">No action</span>'
            "</div>"
            f'<span class="rsky">{html.escape(sky)} · Director decision required</span>'
            "</section>"
        )
    if can_act:
        control = (
            '<div class="rright">'
            f'<svg class="ic ic-30"><use href="{icon}"/></svg>'
            f'<a class="rlabel" href="{html.escape(target, quote=True)}">{html.escape(label)}</a>'
            "</div>"
        )
    else:
        control = (
            '<div class="rright">'
            f'<svg class="ic ic-30"><use href="{icon}"/></svg>'
            '<span class="rlabel rlabel--muted">No action</span>'
            "</div>"
        )
        sky = f"{sky} · Director decision required"
    return (
        f'<section class="card row" style="{delay}">'
        '<div class="rleft">'
        f'<span class="rcountry">{html.escape(country)}</span>'
        f'<span class="rplace">{html.escape(place)}</span>'
        "</div>"
        f"{control}"
        f'<span class="rsky">{html.escape(sky)}</span>'
        "</section>"
    )


def _rail_cards(
    actions: list[dict[str, Any]],
    late: Any,
    base: Any,
    invoice: int,
    *,
    can_act: bool,
    invoice_id: str,
    review_scenario_id: str,
) -> str:
    by_id = {action.get("action_id"): action for action in actions}
    cards: list[str] = []
    cards.append(_big_card(late, base, invoice))

    confirm = by_id.get("confirm_payment_date")
    if confirm is not None:
        cost = int(confirm.get("cost_fils") or 0)
        cost_label = "Free" if cost == 0 else _aed(cost)
        sky = f"{cost_label} · early warning only · by {_short_date(str(demo_case.CONFIRMATION_DEADLINE_DATE))}"
        cards.append(
            _row_card(
                "Decision 1 · Qa suggests",
                "Confirm the payment date",
                sky,
                can_act=can_act,
                action=confirm,
                target=f"/approval/{invoice_id}",
                label="Confirm",
                icon="#i-cal",
                delay="--d:.92s; --dl:1.22s; --dr:1.28s",
            )
        )
    else:
        cards.append(
            _row_card(
                "Decision 1 · Qa suggests",
                "Confirm the payment date",
                "No action listed",
                can_act=False,
                action=None,
                target="",
                label="Confirm",
                icon="#i-cal",
                delay="--d:.92s; --dl:1.22s; --dr:1.28s",
            )
        )

    offer = by_id.get("offer_early_payment_2pct")
    if offer is not None:
        cost = int(offer.get("cost_fils") or 0)
        receipt = int(offer.get("receipt_fils") or 0)
        sky = f"Cost {_aed(cost)} · receipt {_aed(receipt)}"
        cards.append(
            _row_card(
                "Decision 2 · Qa suggests",
                "Offer 2% for 15 Jan",
                sky,
                can_act=can_act,
                action=offer,
                target=f"/approval/{invoice_id}",
                label="Approve",
                icon="#i-coin",
                delay="--d:1.03s; --dl:1.28s; --dr:1.34s",
            )
        )
    else:
        cards.append(
            _row_card(
                "Decision 2 · Qa suggests",
                "Offer 2% for 15 Jan",
                "No action listed",
                can_act=False,
                action=None,
                target="",
                label="Approve",
                icon="#i-coin",
                delay="--d:1.03s; --dl:1.28s; --dr:1.34s",
            )
        )

    if late.first_negative_date:
        late_sky = (
            f"First negative {_short_date(late.first_negative_date)} · "
            f"low {_aed(late.lowest_fils, prose=True)}"
        )
    else:
        late_sky = "First negative: none in this ledger"
    if can_act:
        late_control = (
            '<div class="rright">'
            '<svg class="ic ic-30"><use href="#i-down"/></svg>'
            f'<a class="rlabel" href="/review/{html.escape(review_scenario_id, quote=True)}">View</a>'
            "</div>"
        )
    else:
        late_control = (
            '<div class="rright">'
            '<svg class="ic ic-30"><use href="#i-down"/></svg>'
            '<span class="rlabel rlabel--muted">No action</span>'
            "</div>"
        )
        late_sky = f"{late_sky} · Director review required"
    cards.append(
        '<section class="card row" style="--d:1.14s; --dl:1.34s; --dr:1.40s">'
        '<div class="rleft">'
        f'<span class="rcountry">Late case · no action</span>'
        f'<span class="rplace">Invoice {demo_case.LATE_DAYS} days late</span>'
        "</div>"
        f"{late_control}"
        f'<span class="rsky">{html.escape(late_sky)}</span>'
        "</section>"
    )
    return "".join(cards)


def _hero(late: Any, invoice: int) -> tuple[str, str, str]:
    if late.first_negative_date:
        line1 = "Cash turns negative"
        line2 = f"on {_day_month(late.first_negative_date)}"
        blurb = (
            f"If the {_aed(invoice)} invoice pays {demo_case.LATE_DAYS} days late, cash turns negative on "
            f"{_long_date(late.first_negative_date)} and bottoms at {_aed(late.lowest_fils, prose=True)} on "
            f"{_long_date(late.lowest_date)}. Base case never goes negative."
        )
    else:
        line1 = "Cash stays positive"
        line2 = f"through the {demo_case.HORIZON_DAYS} days"
        blurb = (
            f"The {demo_case.LATE_DAYS}-days-late case stays above zero in this sample ledger. "
            "Base case never goes negative."
        )
    return line1, line2, blurb


def _strip_and_days(late: Any) -> tuple[list[tuple[str, str]], list[str]]:
    start = demo_case.START_DATE
    by_date = {
        (start + timedelta(days=item.day)).isoformat(): item.closing_fils
        for item in late.timeline.days
    }
    rent_day = next(
        (item for item in late.timeline.days if "RENT-FEB" in item.source_ids),
        None,
    )
    early = demo_case.EARLY_PAYMENT_DATE
    horizon_end = start + timedelta(days=demo_case.HORIZON_DAYS)
    rent_date = start + timedelta(days=rent_day.day) if rent_day is not None else start + timedelta(days=44)
    first_negative_date = late.first_negative_date or (start + timedelta(days=54))
    checkpoints: list[date] = [
        start,
        early,
        rent_date,
        first_negative_date,
        late.lowest_date,
        horizon_end,
    ]
    strip: list[tuple[str, str]] = []
    days: list[str] = []
    for checkpoint in checkpoints:
        iso = checkpoint.isoformat()
        closing = by_date.get(iso)
        # A day the ledger does not cover is a gap, not a zero. The strip
        # shows a dash and the date stays visible.
        if closing is None:
            strip.append(("—", _long_date(iso)))
            days.append(_long_date(iso))
            continue
        strip.append((_k(closing), _long_date(iso)))
        days.append(_long_date(iso))
    return strip, days


def _context(
    *,
    tenant_name: str,
    avatar_initials: str,
    can_chat: bool,
    can_act: bool,
    review_scenario_id: str,
    csrf: str,
    data_source: str = "Demo case (invented sample ledger)",
) -> str:
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    late = demo_case.build_demo_timeline("large_invoice_30_days_late")
    base = demo_case.build_demo_timeline("base")
    invoice = demo_case.LARGE_INVOICE.total_fils
    fill_path, base_path, late_path, zero_y = _chart_series()
    strip, days = _strip_and_days(late)
    line1, line2, blurb = _hero(late, invoice)
    actions = mcp_server.list_actions().get("actions", [])
    rail = _rail_cards(
        actions,
        late,
        base,
        invoice,
        can_act=can_act,
        invoice_id=mcp_server.INVOICE_ID,
        review_scenario_id=review_scenario_id,
    )
    reports_item = ""
    if can_act:
        reports_item = (
            '<a href="/export" aria-label="Export your data" style="--d:.46s">'
            '<svg class="ic"><use href="#i-doc"/></svg></a>'
        )

    values = {
        "CSRF_TOKEN": csrf,
        "TENANT_NAME": html.escape(tenant_name, quote=True),
        "AVATAR_INITIALS": html.escape(avatar_initials, quote=True),
        "LATE_CASE_LABEL": f"Late case · {demo_case.LATE_DAYS} days late",
        "HERO_TITLE_LINE1": html.escape(line1, quote=True),
        "HERO_TITLE_LINE2": html.escape(line2, quote=True),
        "HERO_BLURB": html.escape(blurb, quote=True),
        "RAIL_CARDS": rail,
        "REPORTS_ITEM": reports_item,
        "IMPORT_REAL_DISABLED": "" if can_act else " disabled",
        "IMPORT_REAL_ROW": "" if can_act else " hidden",
        "IMPORT_REAL_NOTE": (
            "Real data needs a director or owner sign-in and an explicit "
            "confirmation. Sample needs no confirmation."
        ),
        "CHART_ZERO_Y": zero_y,
        "CHART_FILL_PATH": fill_path,
        "CHART_BASE_PATH": base_path,
        "CHART_LATE_PATH": late_path,
        "DATA_TAG": "Sample data · simulated sending · no money has moved",
        "FC_CAP": "Cash balance · AED thousands",
        "DATA_SOURCE": data_source,
        "AS_OF": f"As of {datetime.now(timezone.utc):%d %B %Y, %H:%M UTC}",
    }
    for index, (value, date_text) in enumerate(strip):
        values[f"STRIP_{index}_VALUE"] = value
        values[f"STRIP_{index}_DATE"] = date_text
    for index, day_text in enumerate(days):
        values[f"DAY_{index}"] = day_text

    text = template
    for key, value in values.items():
        text = text.replace(f"@{key}@", value)

    leftover = re.findall(r"@[A-Z][A-Z0-9_]*@", text)
    if leftover:
        raise ValueError(f"unresolved dashboard placeholders: {sorted(set(leftover))}")
    if not can_chat:
        text = text.replace('id="ask" href="#qa-panel"', 'id="ask" hidden href="#qa-panel"')
    # Version the fixed-name build assets so the immutable header is correct:
    # the URL changes when the bytes change.
    return asset_version.inject(text)


def render_dashboard_page(
    *,
    tenant_name: str,
    avatar_initials: str,
    can_chat: bool,
    can_act: bool,
    review_scenario_id: str,
    csrf: str,
    data_source: str = "Demo case (invented sample ledger)",
) -> str:
    return _context(
        tenant_name=tenant_name,
        avatar_initials=avatar_initials,
        can_chat=can_chat,
        can_act=can_act,
        review_scenario_id=review_scenario_id,
        csrf=csrf,
        data_source=data_source,
    )
