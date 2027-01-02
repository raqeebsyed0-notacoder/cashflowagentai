"""The three short onboarding pages: sign up, test checkout, and how hiring works.

Every number here comes from the plan catalogue or is plain arithmetic written
on the page and labelled as arithmetic. Nothing is charged and nothing moves:
the checkout is test mode with no card and no payment company.

No dash is used as punctuation in any copy here, per the house rule.
"""

from __future__ import annotations

import html

from .. import billing
from ..plans import plan_catalogue


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def _plan_options(selected: int | None = None) -> str:
    rows = []
    for entry in plan_catalogue():
        checked = " checked" if entry["days"] == selected else ""
        rows.append(
            "<label class='plan-option'>"
            f"<input type='radio' name='days' value='{entry['days']}'{checked}>"
            f"<strong class='plan-days'>{entry['days']} days</strong> "
            f"<span class='plan-price'>AED {entry['price_aed']}</span> "
            f"<span class='plan-note'>{entry['daily_qa_questions']} questions a day</span>"
            "</label>"
        )
    return "<fieldset class='plan-options'>" + "".join(rows) + "</fieldset>"


def signup_page(error: str = "", email: str = "") -> str:
    """The sign up page: no invite, no operator step."""
    error_html = (f"<div class='notice notice--error' role='alert'>{_esc(error)}</div>"
                  if error else "")
    return (
        "<section class='card card--signup'>"
        "<p class='eyebrow'>Sign up</p>"
        "<h1>Start a hire</h1>"
        "<p class='helper'>You sign up with an email and a password and you are "
        "inside straight away. There is no invite and no operator step. Choose "
        "a plan and the hire starts as a labelled test/sample: no card, no "
        "charge, no money moved.</p>"
        f"{error_html}"
        "<form method='post' action='/signup' class='signup-form'>"
        "<div class='field'><label for='company'>Company name</label>"
        "<input id='company' name='company' type='text' required autocomplete='organization'></div>"
        "<div class='field-row'><div class='field'><label for='email'>Email</label>"
        f"<input id='email' name='email' type='email' required value='{_esc(email)}' autocomplete='email'></div>"
        "<div class='field'><label for='password'>Password (at least 8 characters)</label>"
        "<input id='password' name='password' type='password' required minlength='8' autocomplete='new-password'></div></div>"
        "<fieldset>"
        "<legend>Choose a plan</legend>"
        f"{_plan_options()}"
        "</fieldset>"
        "<button class='btn btn--primary' type='submit'>Start my hire</button>"
        "</form>"
        "<p class='helper'>Already have an account? <a href='/login'>Sign in</a></p>"
        "</section>"
        "<section class='card'>"
        "<p class='eyebrow'>What happens next</p>"
        "<h2>The hire</h2>"
        "<ul class='plain-list'>"
        "<li>The sandbox opens and the five agents come up one by one.</li>"
        "<li>You upload a file and the team says what it understood.</li>"
        "<li>You ask a question and the chain answers, with the Controller's check.</li>"
        "<li>Day 6 you are told the hire is ending. Continue pays the same team "
        "forward. Do not pay and the sandbox is deleted with a receipt.</li>"
        "</ul>"
        "<p class='helper'><a href='/hiring'>How hiring works, and the income "
        "arithmetic</a></p>"
        "</section>"
    )


def checkout_page(days: int = 7, *, error: str = "") -> str:
    """The test checkout: clearly labelled, no card, one plug-in point."""
    plan = next((entry for entry in plan_catalogue() if entry["days"] == days),
                plan_catalogue()[1])
    provider = billing.payment_provider()
    live = billing.payment_configured() and not billing.checkout_is_test_mode()
    provider_line = (("Payment company: " + _esc(provider) + ". A live charge is "
                     "configured.") if live else
                    ("Payment company: " + _esc(provider or "none")
                     + ". One clean place to plug one in: "
                     "QAFLOOR_PAYMENT_PROVIDER."))
    error_html = (f"<div class='notice notice--error' role='alert'>{_esc(error)}</div>"
                  if error else "")
    return (
        "<section class='card card--checkout'>"
        "<p class='eyebrow'>Checkout</p>"
        "<h1>Test checkout</h1>"
        f"<p class='test-mode'>{_esc(billing.TEST_MODE_LABEL)}</p>"
        f"<p>{_esc(billing.CHECKOUT_LABEL)}</p>"
        f"<p class='helper'>{provider_line}</p>"
        f"{error_html}"
        "<dl class='figures hire-figures'>"
        f"<div><dt>Plan</dt><dd>{_esc(plan['label'])}</dd></div>"
        f"<div><dt>Price</dt><dd>AED {plan['price_aed']}</dd></div>"
        "<div><dt>Questions a day</dt><dd>"
        f"{plan['daily_qa_questions']}</dd></div>"
        "<div><dt>What happens</dt><dd>A hire starts as a labelled "
        "test/sample with no amount and no charge.</dd></div>"
        "</dl>"
        "<form method='post' action='/hire' class='inline-form'>"
        "<input type='hidden' name='action' value='start'>"
        f"<input type='hidden' name='days' value='{plan['days']}'>"
        "<button class='btn btn--primary' type='submit'>Start this plan</button>"
        "</form>"
        "<p class='helper'>There is no card field and no bank detail on this "
        "page on purpose. A real payment company would be added in one place: "
        "the payment provider named above.</p>"
        "<p class='helper'><a href='/signup'>Choose a plan and sign up</a> "
        "<a href='/hire'>Your hire</a></p>"
        "</section>"
    )


def hiring_page() -> str:
    """One short page on what hiring means and the income arithmetic."""
    rows = "".join(
        "<li><strong>%d days</strong> is AED %d, with %d questions a day</li>"
        % (entry["days"], entry["price_aed"], entry["daily_qa_questions"])
        for entry in plan_catalogue()
    )
    return (
        "<section class='card'>"
        "<p class='eyebrow'>Hiring</p>"
        "<h1>What you are buying</h1>"
        "<p class='helper'>You hire the Qafloor CFO team for a number of days. "
        "While the hire is active the team, your files and your memory stay "
        "with your tenant. When the hire ends and you do not continue, the "
        "sandbox is deleted and a receipt is written.</p>"
        "<h2>The plans</h2>"
        f"<ul class='plain-list'>{rows}</ul>"
        "<p class='helper'>Every plan carries 20 questions a day.</p>"
        "<h2>The arithmetic, marked as arithmetic</h2>"
        "<p>100 companies on a 30 day hire at AED 240 each is "
        "<strong>AED 24,000 a month</strong>. That is 100 times 240. It is "
        "arithmetic, not a forecast and not a promise: it assumes all 100 "
        "companies sign up for the 30 day plan and none of them leaves early. "
        "It says nothing about how many companies there will be.</p>"
        "<p class='helper'>The same arithmetic at 7 days is AED 5,600 a month "
        "on 100 companies, and at 15 days it is AED 12,000. Those are the "
        "same multiplication, not separate estimates.</p>"
        "<h2>What is not happening here</h2>"
        "<ul class='plain-list'>"
        "<li>No money moves. The checkout is test mode with no card and no "
        "payment company.</li>"
        "<li>No card is requested and no payment is taken.</li>"
        "<li>The figures above are arithmetic on the plan prices, not revenue "
        "this product has earned.</li>"
        "</ul>"
        "<p class='helper'><a href='/signup'>Sign up</a> "
        "<a href='/hire'>Your hire</a> "
        "<a href='/demo/birth'>Watch a hire being born</a></p>"
        "</section>"
    )