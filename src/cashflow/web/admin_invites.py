"""Operator console for issuing tenant invites.

Only the operator director (the shared /login director session) may reach this
page. A tenant director sees the portal, not this console: invites are an
operator action across tenants, and letting a tenant director create invites
would let them act for tenants they do not run.

The invite token is shown once, on the response that creates it. It is never
stored in plaintext and never listed back from the database.
"""

from __future__ import annotations

import html

from ..tenancy import ROLES

_MAX_EMAIL = 254
_MAX_TTL_HOURS = 720
_STATUS_LABELS = {
    "pending": "Pending",
    "accepted": "Accepted",
    "expired": "Expired",
}


def _esc(value) -> str:
    return html.escape(str(value or ""), quote=True)


def _shell(title: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>qafloor — {_esc(title)}</title>
<script src="/static/theme-init.js"></script>
<link rel="stylesheet" href="/static/theme.css">
<link rel="stylesheet" href="/static/room.css">
</head>
<body>
<a class="skip-link" href="#main">Skip to content</a>
<header class="top">
  <span class="logo-crop logo-crop--light" role="img" aria-label="qafloor"><img src="/static/qafloor-selected-logo-05.png" alt=""></span>
  <div class="top-right"><span class="mono sample-tag">OPERATOR</span></div>
</header>
<main id="main">
{body}
</main>
<footer class="foot"><span class="logo-crop logo-crop--dark" role="img" aria-label="qafloor"><img src="/static/qafloor-selected-logo-05.png" alt=""></span><span>Sample data, simulated sending. No money has moved. Estimates from stated assumptions. Not financial advice. No funds move. Sample data.</span></footer>
<script src="/static/theme.js"></script>
</body>
</html>
"""


def _notice(text: str, kind: str = "notice") -> str:
    return f'<p class="notice {kind}">{_esc(text)}</p>'


def invites_page(*, tenants: list[dict], selected: dict | None,
                invites: list[dict], csrf_token: str,
                new_link: str | None = None,
                new_email: str | None = None,
                new_expires_at: str | None = None,
                error: str | None = None) -> str:
    """The /admin/invites page: create one invite, list this tenant's invites."""
    parts: list[str] = []
    parts.append(
        '<section class="admin-wrap">'
        '<p class="eyebrow">Operator console</p>'
        '<h1>Invites</h1>'
        '<p class="lede">Create a single-use invite for a tenant and send the link '
        'to the person you are inviting. A link expires and cannot be used twice. '
        'This page is for the director account, not for tenant users.</p>'
    )

    if error:
        parts.append(_notice(error, "notice--warn"))

    if new_link:
        parts.append(
            '<div class="notice notice--warn">'
            '<p class="eyebrow" style="margin:0 0 8px">Invite created, show it once</p>'
            '<p class="helper" style="margin:0 0 8px">Send this link to '
            f'{_esc(new_email or "the invitee")}. It expires at '
            f"{_esc(new_expires_at or 'the invite expiry')} "
            "and cannot be retrieved again.</p>"
            f'<input class="invite-link" readonly value="{_esc(new_link)}" '
            'aria-label="Invite link">'
            "</div>"
        )

    if not tenants:
        parts.append(_notice("No tenants yet. Create a tenant before inviting anyone."))
    else:
        options = []
        for tenant in tenants:
            label = f'{_esc(tenant["name"])} ({_esc(tenant["status"])})'
            selected_attr = " selected" if tenant is selected else ""
            options.append(
                f'<option value="{_esc(tenant["id"])}"{selected_attr}>{label}</option>'
            )
        parts.append(
            '<form method="post" action="/admin/invites" class="invite-form">'
            '<input type="hidden" name="csrf_token" value="'
            f'{_esc(csrf_token)}">'
            '<label for="tenant_id">Tenant</label>'
            f'<select id="tenant_id" name="tenant_id" required>{"".join(options)}</select>'
            '<label for="email">Email</label>'
            f'<input id="email" name="email" type="email" maxlength="{_MAX_EMAIL}" '
            'required autocomplete="off" placeholder="name@example.com">'
            '<label for="role">Role</label>'
            '<select id="role" name="role">'
            + "".join(
                f'<option value="{_esc(role)}">{_esc(role)}</option>' for role in ROLES
            )
            + "</select>"
            '<label for="ttl_hours">Link lifetime (hours)</label>'
            f'<input id="ttl_hours" name="ttl_hours" type="number" min="1" '
            f'max="{_MAX_TTL_HOURS}" value="72" required>'
            '<button class="btn btn--primary" type="submit">Create invite</button>'
            "</form>"
        )

    if selected is not None:
        rows = []
        for invite in invites:
            status = _STATUS_LABELS.get(invite["status"], _esc(invite["status"]))
            rows.append(
                "<tr>"
                f'<td>{_esc(invite["email"])}</td>'
                f'<td>{_esc(invite["role"])}</td>'
                f'<td><span class="status-chip">{status}</span></td>'
                f'<td class="mono">{_esc(invite["expires_at"] or "—")}</td>'
                f'<td class="mono">{_esc(invite["used_at"] or "—")}</td>'
                "</tr>"
            )
        if not rows:
            rows.append(
                '<tr><td colspan="5" class="muted">No invites for this tenant yet.</td></tr>'
            )
        parts.append(
            '<div class="invite-list">'
            f'<h2>Invites for {_esc(selected["name"])}</h2>'
            '<table class="invite-table">'
            "<thead><tr><th>Email</th><th>Role</th><th>Status</th>"
            "<th>Expires</th><th>Used</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody>"
            "</table>"
            "</div>"
        )

    parts.append(
        '<p class="helper"><a href="/room">Open the tenant room</a></p>'
        '<form method="post" action="/logout" class="inline-form">'
        '<input type="hidden" name="csrf_token" value="' + _esc(csrf_token) + '">'
        '<button class="linklike" type="submit">Sign out</button>'
        "</form>"
        "</section>"
    )
    return _shell("invites", "".join(parts))


def invite_landing_page() -> str:
    """The /invite fallback: there is no passwordless accept form any more."""
    return _shell(
        "invite",
        '<section class="login-wrap">'
        '<p class="eyebrow">Invite</p>'
        "<h1>You need an invite link</h1>"
        '<p class="lede">Open the link your Qafloor director sent you. It opens '
        "the page where you set a password. If you have no link, ask your "
        "director for one.</p>"
        '<p class="helper"><a href="/login">Already have an account? Sign in</a>.</p>'
        "</section>",
    )


def invite_accept_page(*, email: str = "", token: str = "",
                      error: str | None = None, csrf_token: str = "") -> str:
    """The /invite/accept sign-up page: set a password with a single-use link.

    The form carries a CSRF token bound to the visitor's pre-session cookie,
    so a POST driven from another site cannot accept the invite. The token is
    rendered escaped and compared in constant time by the handler.
    """
    parts = [
        '<section class="login-wrap">',
        '<p class="eyebrow">Invite</p>',
        "<h1>Accept your invite</h1>",
        '<p class="lede">Set a password for your Qafloor account. The invite link '
        "is single-use and expires. Your email must match the address the invite "
        "was sent to.</p>",
    ]
    if error:
        parts.append(_notice(error, "notice--warn"))
    parts.append(
        '<form method="post" action="/invite/accept">'
        '<input type="hidden" name="csrf_token" value="' + _esc(csrf_token) + '">'
        '<label for="email">Email</label>'
        f'<input id="email" name="email" type="email" autocomplete="username" '
        f'value="{_esc(email)}" required>'
        '<label for="token">Invite link token</label>'
        f'<input id="token" name="token" type="text" autocomplete="off" '
        f'value="{_esc(token)}" required>'
        '<label for="password">Password (at least 8 characters)</label>'
        '<input id="password" name="password" type="password" '
        'autocomplete="new-password" minlength="8" required>'
        '<label for="confirm">Confirm password</label>'
        '<input id="confirm" name="confirm" type="password" '
        'autocomplete="new-password" minlength="8" required>'
        '<button class="btn btn--primary" type="submit">Set password and continue</button>'
        "</form>"
        '<p class="helper">Already have an account? <a href="/login">Sign in</a>. '
        'No invite yet? Ask your Qafloor director for a link.</p>'
        "</section>"
    )
    return _shell("accept your invite", "".join(parts))