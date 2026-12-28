"""The specialist checks panel, shared by the chat page and the approval room.

Every figure in the panel is a value the reply already carries from a pure-code
recomputation. This module renders stored data only: it computes nothing and
fills nothing in.
"""

from __future__ import annotations

import html

__all__ = ["checks_panel_html"]


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def checks_panel_html(checks: dict | None) -> str:
    """Render the six checks behind a reply, straight from stored data."""
    if not checks or not checks.get("checks"):
        return ""
    rows = []
    for item in checks["checks"]:
        stopped = item.get("status") != "ok"
        figure = "not shown" if stopped else _esc(item.get("figure", ""))
        state = (
            "<span class='check-state check-state--stop'>STOPPED</span>"
            if stopped
            else "<span class='check-state check-state--ok'>OK</span>"
        )
        rows.append(
            "<li class='check-row'>"
            f"<span class='check-area'>{_esc(item.get('label', item.get('area', '')))}</span>"
            f"<span class='check-figure'>{figure}</span>"
            f"<span class='check-finding'>{_esc(item.get('finding', ''))}</span>"
            f"{state}</li>"
        )
    label = _esc(checks.get("sample_label", ""))
    return (
        "<div class='checks-panel' role='group' "
        "aria-label='Specialist checks behind this answer'>"
        "<p class='checks-title'>Checks behind this answer</p>"
        f"<p class='checks-sample'>Fleet analysis sample: {label}. This is the "
        "fleet dataset behind the specialist checks, separate from the chat "
        "demo case. Simulated, not real accounts. Nothing here approves, "
        "rejects or sends.</p>"
        "<ul class='checks'>"
        + "".join(rows)
        + "</ul></div>"
    )