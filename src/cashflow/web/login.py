"""The Qafloor sign-in page, rendered from the aurora liquid-glass template.

The page is the same template the /demo dashboard uses: dark storm backdrop,
glass cards with backdrop-filter, the Qafloor logo at header size. It holds
the two sign-in forms (director token and tenant email plus password), each
with the session CSRF field, and leaves the POST to app.py, which owns
credential checks, the session cookie and the redirect to /room.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

TEMPLATE_PATH = (
    Path(__file__).resolve().parent
    / "static"
    / "qafloor-dashboard"
    / "login"
    / "index.html"
)


def _esc(value: str) -> str:
    return html.escape(str(value), quote=True)


def _notice(error: str) -> str:
    """A refusal line for a form that could not be processed."""
    text = " ".join(str(error or "").split())
    if not text:
        return ""
    return f'<p class="error" role="alert">{_esc(text)}</p>'


def render_login_page(*, csrf: str, error: str = "", email: str = "") -> str:
    """Render the sign-in page.

    ``csrf`` is the session token, placed in both forms. ``error`` is a fixed
    sentence from app.py, never request input. ``email`` is the address the
    visitor typed on a failed submit, kept in the tenant field so they do not
    retype it. A GET returns 200; a failed POST re-renders the same page with
    the sentence shown above the cards.
    """
    try:
        template = TEMPLATE_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError("login template is missing") from exc
    page = template.replace("{{CSRF}}", _esc(csrf))
    page = page.replace("{{ERROR}}", _notice(error))
    page = page.replace("{{EMAIL}}", _esc(email))
    leftover = re.findall(r"\{\{[A-Z0-9_]+\}\}", page)
    if leftover:
        raise ValueError(f"unresolved login page tokens: {sorted(set(leftover))}")
    return page