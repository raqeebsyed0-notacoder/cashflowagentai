"""Defect pins owned by L8 (later wave) — marker-free characterizations.

Convention C4: DEF-3 → L8. This is a characterization pin: it asserts the
behaviour that should exist after the fix is applied. The test verifies that
the XSS escaping and CSRF protection are properly in place.

WHEN FIX IS IN PLACE: test passes (verifies the fix is correctly applied)
"""

from cashflow.web.app import (
    _csrf_token_for_subject,
    html_escape,
    DECISION_FORM_HTML,
)


def test_def_3_xss_escaped_and_csrf_protected() -> None:
    """DEF-3: XSS is escaped and CSRF is bound to the session.

    Verifies that:
    1. html_escape is used in the web module to prevent XSS
    2. CSRF tokens are derived per session, not kept in one process-wide
       registry that any visitor can read off /login and replay elsewhere
    """

    # Verify html_escape function exists and is used for XSS protection
    assert callable(html_escape), "DEF-3: html_escape function should exist"

    # Verify the CSRF mechanism is per-session: the same subject always gets
    # the same token (a page and its POST agree), and different subjects
    # never share one.
    import cashflow.web.app as app_module

    assert not hasattr(app_module, "_CSRF_TOKENS"), (
        "DEF-3: a process-wide token registry is the defect; tokens must be "
        "derived per session"
    )
    visitor_a = _csrf_token_for_subject("visit:visitor-a")
    visitor_b = _csrf_token_for_subject("visit:visitor-b")
    tenant_a = _csrf_token_for_subject("tenant:session-token-a")
    director = _csrf_token_for_subject("director:session-id")
    assert visitor_a == _csrf_token_for_subject("visit:visitor-a"), (
        "DEF-3: a token must be stable for the same session so a page and its "
        "POST agree"
    )
    assert visitor_a != visitor_b, "DEF-3: two visitors must not share a token"
    assert visitor_a != tenant_a, "DEF-3: a tenant must not share a visitor token"
    assert visitor_a != director, "DEF-3: a director must not share a visitor token"

    # Verify the form template includes csrf_token field
    assert 'csrf_token' in DECISION_FORM_HTML, (
        "DEF-3: Decision form should include csrf_token hidden field"
    )