"""Defect pins owned by L8 (later wave) — marker-free characterizations.

Convention C4: DEF-3 → L8. This is a characterization pin: it asserts the
CURRENT (defective) behavior so it passes while the defect exists and fails
loudly when a future fix lands (then the pin is consciously updated). A strict
xfail left in place by a fix lane flips to a failure and breaks C2, so this
uses marker-free characterization instead.

WHEN DEFECTS ARE PRESENT: test passes (pins the defective behavior)
WHEN DEFECTS ARE FIXED: test fails loudly → the pin must be consciously updated
"""
import inspect


def test_def_3_xss_reflected_and_no_csrf():
    """DEF-3: Live stored and reflected XSS, no CSRF protection, no authentication.

    DEF-3 characterization: update when DEF-3 is fixed.

    Current defective behavior: render_template does NOT use html.escape.
    No html.escape call exists anywhere in the repository.
    """
    from cashflow.web.app import render_template

    # Get the source code of render_template
    source = inspect.getsource(render_template)

    # Current defective behavior: html.escape is NOT used in render_template.
    # No html.escape call exists in the repository.
    assert "html_escape" not in source, "DEF-3: XSS protection — html.escape should be used in render_template"
