"""Rendered-page tests for the signed-in Qafloor dashboard.

Every figure below is recomputed from the forecast code, never copied from the
template, so a hardcoded number cannot pass. The page must agree with a direct
``demo_case.build_demo_timeline`` call for the base, early-payment and 30-days-
late cases and with ``mcp_server.list_actions`` for the two decisions.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from html.parser import HTMLParser

import pytest

from cashflow import demo_case, mcp_server
from cashflow.web import asset_version, dashboard

TENANT = "Layla Hassan"
INITIALS = "LH"
CSRF = "test-csrf-token"
REVIEW_SCENARIO = "large_invoice_30_days_late"
CAVEAT = "Sample data · simulated sending · no money has moved"
MINUS = "\u2212"


def render(**overrides: object) -> str:
    kwargs = {
        "tenant_name": TENANT,
        "avatar_initials": INITIALS,
        "can_chat": True,
        "can_act": True,
        "review_scenario_id": REVIEW_SCENARIO,
        "csrf": CSRF,
    }
    kwargs.update(overrides)
    return dashboard.render_dashboard_page(**kwargs)


def template() -> str:
    return dashboard.TEMPLATE_PATH.read_text(encoding="utf-8")


# -- independent money formatting (not the renderer's own helpers) ----------


def k_expected(fils: int) -> str:
    """AED thousands rounded to the nearest thousand, minus sign first."""
    return f"{MINUS if fils < 0 else ''}{int(abs(fils) / 100_000 + 0.5)}k"


def aed_expected(fils: int) -> str:
    """AED with a thousands separator; negative keeps the minus after the mark."""
    return f"AED {MINUS if fils < 0 else ''}{abs(fils) // 100:,}"


def prose_aed_expected(fils: int) -> str:
    """Prose puts the minus before the currency."""
    return f"{MINUS}AED {abs(fils) // 100:,}" if fils < 0 else aed_expected(fils)


def short_date(iso: str) -> str:
    day = date.fromisoformat(iso)
    return f"{day.day} {day.strftime('%b')}"


def long_date(iso: str) -> str:
    day = date.fromisoformat(iso)
    return f"{day.day} {day.strftime('%B %Y')}"


# -- the six strip checkpoints, derived from the ledger ----------------------


def strip_expectations() -> list[tuple[str, str]]:
    start = demo_case.START_DATE
    late = demo_case.build_demo_timeline("large_invoice_30_days_late")
    closing = {
        (start + timedelta(days=day.day)).isoformat(): day.closing_fils
        for day in late.timeline.days
    }
    rent_day = next(
        day.day for day in late.timeline.days if "RENT-FEB" in day.source_ids
    )
    checkpoints = [
        start,
        demo_case.EARLY_PAYMENT_DATE,
        start + timedelta(days=rent_day),
        late.first_negative_date,
        late.lowest_date,
        start + timedelta(days=demo_case.HORIZON_DAYS),
    ]
    return [
        (k_expected(closing[checkpoint.isoformat()]), long_date(checkpoint.isoformat()))
        for checkpoint in checkpoints
    ]


def strip_from_page(page: str) -> list[tuple[str, str]]:
    return re.findall(
        r'<span class="tval">([^<]*)</span><span class="tdate">([^<]*)</span>', page
    )


def big_temp(page: str) -> str:
    return re.search(r'<div class="big-temp">([^<]*)<i>AED</i></div>', page).group(1)


def big_metrics(page: str) -> list[tuple[str, str]]:
    return re.findall(r"<strong>([^<]*)</strong><span>([^<]*)</span>", page)


def late_result() -> demo_case.DemoResult:
    return demo_case.build_demo_timeline("large_invoice_30_days_late")


# -- structure -------------------------------------------------------------


class _ButtonSurvey(HTMLParser):
    """Collect every button with whether it sits in a form or has a target."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.buttons: list[dict[str, object]] = []
        self._form_depth = 0
        self._button: int | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_map = dict(attrs)
        if tag == "form":
            self._form_depth += 1
        elif tag == "button":
            self._button = len(self.buttons)
            self.buttons.append(
                {
                    "in_form": self._form_depth > 0,
                    "type": attrs_map.get("type", "submit"),
                    "name": attrs_map.get("name"),
                    "value": attrs_map.get("value"),
                    "href": attrs_map.get("href"),
                    "data_href": attrs_map.get("data-href"),
                    "text": "",
                }
            )

    def handle_endtag(self, tag: str) -> None:
        if tag == "form" and self._form_depth:
            self._form_depth -= 1
        elif tag == "button":
            self._button = None

    def handle_data(self, data: str) -> None:
        if self._button is not None:
            self.buttons[self._button]["text"] += data


def dead_buttons(page: str) -> list[dict[str, object]]:
    survey = _ButtonSurvey()
    survey.feed(page)
    return [
        button
        for button in survey.buttons
        if not button["in_form"] and not button["href"] and not button["data_href"]
    ]


# -- money unit ------------------------------------------------------------


def test_money_unit_is_aed_thousands_not_thousands_of_fils() -> None:
    page = render()
    assert "14,500k" not in page, "the old 1,000-fils divisor leaked into the page"
    assert "145k" in page
    assert strip_from_page(page) == strip_expectations()
    assert len(strip_expectations()) == 6


def test_strip_values_equal_forecast_closing_balances() -> None:
    page = render()
    closing = {
        (demo_case.START_DATE + timedelta(days=day.day)).isoformat(): day.closing_fils
        for day in late_result().timeline.days
    }
    assert k_expected(closing["2026-12-23"]) == "145k"
    assert k_expected(closing["2027-01-15"]) == "134k"
    assert k_expected(closing["2027-02-05"]) == "23k"
    assert k_expected(closing["2027-02-15"]) == "−15k"
    assert k_expected(closing["2027-03-05"]) == "−82k"
    assert k_expected(closing["2027-03-23"]) == "34k"
    # The strip carries full dates with year, per the data-truth rule.
    assert strip_from_page(page) == [
        ("145k", long_date("2026-12-23")),
        ("134k", long_date("2027-01-15")),
        ("23k", long_date("2027-02-05")),
        ("−15k", long_date("2027-02-15")),
        ("−82k", long_date("2027-03-05")),
        ("34k", long_date("2027-03-23")),
    ]


def test_big_card_and_metrics_equal_forecast() -> None:
    page = render()
    late = late_result()
    base = demo_case.build_demo_timeline("base")
    invoice = demo_case.LARGE_INVOICE.total_fils

    assert big_temp(page) == k_expected(late.lowest_fils) == "−82k"
    metrics = big_metrics(page)
    assert ("15 Feb", "first negative") in metrics
    assert ("5 Mar", "lowest day") in metrics
    assert (aed_expected(base.lowest_fils), "base low") in metrics
    assert (aed_expected(invoice), "invoice") in metrics
    assert aed_expected(base.lowest_fils) == "AED 14,000"
    assert aed_expected(invoice) == "AED 96,000"


def test_hero_and_blurb_use_forecast_dates() -> None:
    page = render()
    late = late_result()
    invoice = demo_case.LARGE_INVOICE.total_fils
    assert "Cash turns negative" in page
    assert f"on {short_date(late.first_negative_date.isoformat())}" in page
    blurb = re.search(r'<p class="blurb">(.*?)</p>', page, re.S).group(1)
    assert blurb == (
        f"If the {aed_expected(invoice)} invoice pays {demo_case.LATE_DAYS} days late, "
        f"cash turns negative on {long_date(late.first_negative_date.isoformat())} and "
        f"bottoms at {prose_aed_expected(late.lowest_fils)} on "
        f"{long_date(late.lowest_date.isoformat())}. Base case never goes negative."
    )
    assert CAVEAT in page


def test_rail_figures_come_from_list_actions() -> None:
    actions = {a["action_id"]: a for a in mcp_server.list_actions()["actions"]}
    page = render()
    late = late_result()

    confirm = actions["confirm_payment_date"]
    confirm_cost = (
        "Free" if int(confirm["cost_fils"]) == 0 else aed_expected(int(confirm["cost_fils"]))
    )
    assert f"{confirm_cost} · early warning only · by " in page
    assert short_date(demo_case.CONFIRMATION_DEADLINE_DATE.isoformat()) in page

    offer = actions["offer_early_payment_2pct"]
    assert f"Cost {aed_expected(int(offer['cost_fils']))}" in page
    assert f"receipt {aed_expected(int(offer['receipt_fils']))}" in page

    # The offer belongs to the early-payment scenario, not a typed constant.
    early = demo_case.build_demo_timeline("early_payment_2_percent")
    assert int(offer["lowest_fils"]) == early.lowest_fils == 1_208_000
    assert aed_expected(int(offer["lowest_fils"])) == "AED 12,080"

    assert f"First negative {short_date(late.first_negative_date.isoformat())}" in page
    assert f"low {prose_aed_expected(late.lowest_fils)}" in page


def test_early_case_low_is_worse_than_base() -> None:
    base = demo_case.build_demo_timeline("base")
    early = demo_case.build_demo_timeline("early_payment_2_percent")
    late = late_result()
    assert early.lowest_fils == 1_208_000 < base.lowest_fils == 1_400_000
    assert late.lowest_fils == -8_200_000 < early.lowest_fils
    assert late.first_negative_date is not None


# -- template and page structure -------------------------------------------


def test_template_carries_no_hard_typed_money_figures() -> None:
    text = template()
    # CSS colours and geometry are not money; drop style and sprite blocks first.
    body = re.sub(r"<style.*?</style>", "", text, flags=re.S)
    body = re.sub(r"<svg.*?</svg>", "", body, flags=re.S)
    literals = re.findall(r"AED\s?[\d,]+|\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+k\b", body)
    assert literals == [], f"hardcoded figures in the template: {literals}"


def test_no_scripted_answer_or_fake_question() -> None:
    text = template()
    assert "In the base case, no." not in text
    assert "Qa returned" not in text
    thread = re.search(r'id="qa-thread"[^>]*>(.*?)</div>', text, re.S)
    assert thread is not None
    assert thread.group(1).strip() == "", "the thread must start empty"


def test_csrf_meta_single_external_script_and_no_inline_js() -> None:
    text = asset_version.inject(template())
    assert re.search(r'<meta name="csrf-token" content="@CSRF_TOKEN@">', text)
    scripts = re.findall(r"<script[^>]*>", text)
    assert len(scripts) == 1
    # The script is external and versioned with the build, never inline.
    assert re.fullmatch(
        r'<script src="/static/qafloor-dashboard/v[0-9a-f]{%d}/app.js">'
        % asset_version.VERSION_LENGTH,
        scripts[0],
    ), scripts[0]
    assert not re.search(r"<script(?![^>]*\bsrc=)", text), "inline script found"
    assert "</script>" not in text.replace(
        f'<script src="/static/qafloor-dashboard/v{asset_version.build_id()}/app.js"></script>',
        "",
    )
    assert "javascript:" not in text.lower()
    assert "onclick=" not in text.lower()
    assert "onerror=" not in text.lower()


def test_no_dead_buttons() -> None:
    page = render()
    dead = dead_buttons(page)
    assert dead == [], f"buttons with no form and no target: {dead}"
    # Seven controls: the five above, plus the Import CSV trigger and its
    # close link. Both are live and point at the drawer.
    assert len(_buttons(page)) == 7
    assert _has_target("qa-toggle", "data-href", "#qa-working", page)
    assert _has_target("import-open", "data-href", "#import-panel", page)
    assert re.search(r'id="import-close"[^>]*href="#import-panel"', page)


def _buttons(page: str) -> list[dict[str, object]]:
    survey = _ButtonSurvey()
    survey.feed(page)
    return survey.buttons


def _has_target(button_id: str, attribute: str, value: str, page: str) -> bool:
    return re.search(
        rf'id="{button_id}"[^>]*{attribute}="{re.escape(value)}"', page
    ) is not None


def test_tenant_identity_and_aria_state() -> None:
    page = render(tenant_name="Layla Hassan", avatar_initials="LH")
    assert "Layla Hassan" in page
    assert ">LH<" in page
    assert re.search(
        r'id="ask" href="#qa-panel" aria-controls="qa-panel" aria-expanded="false"', page
    )


def test_signed_out_role_hides_chat_and_actions() -> None:
    page = render(can_chat=False, can_act=False)
    assert 'id="ask" hidden href="#qa-panel"' in page
    assert "No action" in page
    assert "/approval/" not in page
    assert "/review/" not in page


def test_render_has_no_unresolved_placeholders() -> None:
    assert not re.search(r"@[A-Z][A-Z0-9_]*@", render())


def test_render_is_deterministic_per_request() -> None:
    assert render() == render()
    other = render(tenant_name="Another Sample Tenant", avatar_initials="AS")
    assert "Layla Hassan" not in other
    assert "Another Sample Tenant" in other
    # Only the identity changes; every figure must not.
    for figure in (
        "145k",
        "134k",
        "−82k",
        "AED 14,000",
        "AED 96,000",
        "AED 1,920",
        "AED 94,080",
    ):
        assert figure in other


@pytest.mark.parametrize(
    "scenario",
    ["base", "early_payment_2_percent", "large_invoice_30_days_late"],
)
def test_forecast_scenarios_are_deterministic(scenario: str) -> None:
    first = demo_case.build_demo_timeline(scenario)
    second = demo_case.build_demo_timeline(scenario)
    assert first.lowest_fils == second.lowest_fils
    assert first.first_negative_date == second.first_negative_date
    assert [day.closing_fils for day in first.timeline.days] == [
        day.closing_fils for day in second.timeline.days
    ]
