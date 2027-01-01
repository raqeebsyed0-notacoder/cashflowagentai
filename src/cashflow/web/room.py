"""Portal approval room over the MCP pack state. Item 1 only.

Same packs, same content hash, same state file as cashflow.mcp_server.
The director approves or rejects by click in the portal. The agent has
no approval tool and no route here runs an agent. A pack is prepared by
the existing MCP tools; if none exists the room says so plainly.

Sample data only, simulated sending only, no money moves.
"""

from __future__ import annotations

import html
from datetime import datetime, timezone
from pathlib import Path

from .. import demo_case, mcp_server, qa_chat
from ..tenancy import NotFound, PermissionDenied
from ..mcp_server import _content_hash, _forecast, audit_log, load_state, save_state, state_lock
from .checks_ui import checks_panel_html
from . import voice as voice_ui

SAMPLE_LABEL = mcp_server.SAMPLE_LABEL


def resolve_state_path(session_key: str | None = None) -> Path:
    """Delegate to the one resolution point in mcp_server."""
    return mcp_server.resolve_state_path(session_key)


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def latest_pack(state: dict) -> dict | None:
    packs = state.get("packs") or {}
    if not packs:
        return None
    return list(packs.values())[-1]


def pack_status(state: dict, pack: dict) -> str:
    pack_id = pack["pack_id"]
    if pack_id in state.get("sends", {}):
        return "Sent (simulated)"
    if pack_id in state.get("rejections", {}):
        return "Rejected"
    if pack_id in state.get("approvals", {}):
        return "Approved"
    return "Prepared, waiting for director"


def tenant_pack(store, tenant_id: str) -> dict | None:
    """The newest pack a tenant prepared, read from the tenant database.

    The tenant DB is the source of truth for tenant packs; the MCP state
    file is not read for a tenant.
    """
    packs = store.list_packs(tenant_id)
    if not packs:
        return None
    row = packs[-1]
    pack = dict(row["data"] or {})
    pack["id"] = row["id"]
    pack["pack_id"] = pack.get("pack_id") or row["id"]
    pack["db_created_by"] = row["created_by"]
    pack["db_created_at"] = row["created_at"]
    pack["db_created_at_iso"] = str(row["created_at"] or "")
    return pack


def tenant_approvals(store, tenant_id: str, pack_id: str) -> list[dict]:
    return [a for a in store.list_approvals(tenant_id)
            if str(a.get("pack_id") or "") == str(pack_id)]


def tenant_status(pack: dict, approvals: list[dict]) -> str:
    if pack.get("_send"):
        return "Sent (simulated)"
    if any(a.get("decision") == "rejected" for a in approvals):
        return "Rejected"
    if any(a.get("decision") == "approved" for a in approvals):
        return "Approved"
    return "Prepared, waiting for director"


def tenant_approvals_html(approvals: list[dict]) -> str:
    """The named decisions on a tenant pack, with time and actor."""
    if not approvals:
        return ""
    rows = "".join(
        "<li>"
        f"<span class='mono'>{_esc(a.get('created_at') or '')}</span> "
        f"<strong>{_esc('Approved' if a.get('decision') == 'approved' else 'Rejected')}</strong> "
        f"by {_esc(a.get('actor_email') or a.get('actor') or a.get('actor_user_id') or '')}"
        + (f" — {_esc(a.get('note'))}" if a.get("note") else "")
        + "</li>"
        for a in approvals
    )
    return f"<p class='helper'>Director decisions</p><ul>{rows}</ul>"


def _tenant_pack_data(pack: dict) -> dict:
    """Return the pack body stored in the tenant database, with its id and title.

    The store keeps the pack JSON under data; the room and the decision
    handlers need the JSON fields (figures, content_hash, _send) directly.
    Both the stored row and an already unpacked row are accepted.
    """
    data = pack.get("data")
    if isinstance(data, dict):
        out = dict(data)
        out.setdefault("id", pack.get("id"))
        out.setdefault("title", pack.get("title"))
        return out
    return pack


def tenant_decide(store, tenant_id: str, pack_id: str, session_token: str,
                  actor: dict | None, decision: str) -> tuple[bool, str]:
    """Record a director decision on a tenant pack in the tenant database.

    The role is checked by the store from the invite, never from the form.
    A viewer is refused. The pack content hash is stored with the decision so
    a later send can prove the approved pack is the one being sent.
    """
    pack = store.get_pack(tenant_id, pack_id)
    if pack is None:
        return False, "Unknown pack. Nothing approved."
    try:
        approval = store.record_approval(
            tenant_id, session_token, decision=decision, pack_id=pack_id,
            content_hash=str(_tenant_pack_data(pack).get("content_hash") or ""),
        )
    except PermissionDenied:
        return False, "Director decision required."
    except NotFound:
        return False, "Unknown pack. Nothing approved."
    except Exception:
        return False, "Decision could not be recorded. Nothing changed."
    label = "Approved" if decision == "approved" else "Rejected"
    return True, (f"{label} {pack_id} by "
                 f"{approval.get('actor_email') or 'director'} at "
                 f"{approval.get('created_at')}.")


def tenant_send(store, tenant_id: str, pack_id: str, session_token: str,
                actor: dict | None) -> tuple[bool, str]:
    """Record a simulated send of an approved tenant pack, in the database."""
    pack = store.get_pack(tenant_id, pack_id)
    if pack is None:
        return False, "Unknown pack. Nothing sent."
    body = _tenant_pack_data(pack)
    approvals = [a for a in store.list_approvals(tenant_id)
                 if str(a.get("pack_id") or "") == str(pack_id)
                 and a.get("decision") == "approved"]
    if not approvals:
        return False, "No director approval for this pack. Nothing sent."
    if str(approvals[-1].get("content_hash") or "") != str(body.get("content_hash") or ""):
        return False, "Pack changed after approval. Nothing sent."
    if body.get("_send"):
        return False, "Pack already sent (simulated)."
    actor_id = ((actor or {}).get("user_id")
                    or (actor or {}).get("email") or "director")
    actor_email = (actor or {}).get("email") or ""
    receipt = (f"Simulated send receipt for {pack_id}. Sample data, "
               "simulated sending. Nothing was sent for real.")
    try:
        store.update_pack(tenant_id, pack_id, body, actor=actor_id,
                          actor_email=actor_email, receipt=receipt)
    except Exception:
        return False, "Send could not be recorded. Nothing was sent."
    return True, receipt


def _actor_fields(actor: dict | None) -> dict:
    """Name the signed-in actor on an audit row.

    A tenant carries a real user id and email. The shared director login has
    no user record, so it is labelled as the portal operator instead of
    being given a fabricated identity.
    """
    if actor is None:
        return {
            "tenant_id": "",
            "actor_user_id": "director",
            "actor_email": "",
            "actor_role": "director",
            "actor": "director (portal)",
        }
    return {
        "tenant_id": actor.get("tenant_id", ""),
        "actor_user_id": actor.get("user_id", ""),
        "actor_email": actor.get("email", ""),
        "actor_role": actor.get("role", ""),
        "actor": actor.get("email", ""),
    }


def approve_pack(pack_id: str, session_key: str | None = None,
                 actor: dict | None = None) -> tuple[bool, str]:
    actor_fields = _actor_fields(actor)
    with state_lock(session_key):
        state = load_state(session_key)
        pack = state["packs"].get(pack_id)
        if pack is None:
            audit_log("portal_approve", "refused", pack_id=pack_id,
                      reason="unknown pack", **actor_fields)
            return False, "Unknown pack. Nothing approved."
        if pack_id in state.get("rejections", {}):
            return False, "Pack was rejected. Nothing approved."
        if pack_id in state["approvals"]:
            return False, "Pack already approved."
        content_hash = _content_hash(pack)
        if pack.get("content_hash") != content_hash:
            audit_log("portal_approve", "refused", pack_id=pack_id,
                      reason="pack hash mismatch", **actor_fields)
            return False, "Pack content does not match its stored hash. Nothing approved."
        state["approvals"][pack_id] = {
            "content_hash": content_hash,
            "approved_by": actor_fields["actor"],
            "approved_by_user_id": actor_fields["actor_user_id"],
            "approved_by_email": actor_fields["actor_email"],
        }
        save_state(state, session_key)
        audit_log("portal_approve", "ok", pack_id=pack_id, content_hash=content_hash,
                  **actor_fields)
        return True, f"Approved {pack_id} at content hash {content_hash}."


def reject_pack(pack_id: str, session_key: str | None = None,
                actor: dict | None = None) -> tuple[bool, str]:
    actor_fields = _actor_fields(actor)
    with state_lock(session_key):
        state = load_state(session_key)
        pack = state["packs"].get(pack_id)
        if pack is None:
            audit_log("portal_reject", "refused", pack_id=pack_id,
                      reason="unknown pack", **actor_fields)
            return False, "Unknown pack. Nothing rejected."
        if pack_id in state["sends"]:
            return False, "Pack already sent (simulated). Rejection changes nothing."
        state.setdefault("rejections", {})[pack_id] = {
            "content_hash": _content_hash(pack),
            "rejected_by": actor_fields["actor"],
            "rejected_by_user_id": actor_fields["actor_user_id"],
            "rejected_by_email": actor_fields["actor_email"],
        }
        state["approvals"].pop(pack_id, None)
        save_state(state, session_key)
        audit_log("portal_reject", "ok", pack_id=pack_id, **actor_fields)
        return True, f"Rejected {pack_id}. Nothing was executed."


def send_pack(pack_id: str, session_key: str | None = None,
              actor: dict | None = None) -> tuple[bool, str]:
    """Simulated send through the same code the MCP tool uses."""
    result = mcp_server._simulate_send(pack_id, session_key,
                                       actor_fields=_actor_fields(actor))
    if result.get("ok"):
        return True, result["receipt"]
    return False, result.get("reason", "Refused.")


def reset_sample(session_key: str | None = None) -> None:
    with state_lock(session_key):
        save_state({"packs": {}, "approvals": {}, "sends": {}, "rejections": {}},
                   session_key)
    audit_log("portal_reset", "ok")


def _figures_html(pack: dict) -> str:
    figures = pack["figures"]
    action = figures["action"]
    rows = [
        ("Action", action["title"]),
        ("Cost", action["cost"]),
        ("Effect", action["effect"]),
        ("Depends on", action["depends_on"]),
        ("Base case lowest", f"{figures['base_lowest']} on {figures['base_lowest_date']}"),
        ("Late case first negative", figures["late_first_negative_date"]),
        ("Late case lowest", figures["late_lowest"]),
        ("Director discount cap", f"{demo_case.DIRECTOR_CAP_PERCENT} percent"),
        ("Sample start", demo_case.START_DATE.isoformat()),
    ]
    items = "".join(
        f"<div class='row'><dt>{_esc(k)}</dt><dd>{_esc(v)}</dd></div>"
        for k, v in rows
    )
    return f"<dl class='figures'>{items}</dl>"


def _last_checks(session_key: str | None) -> dict | None:
    """The six checks carried by the newest Qa reply, when there is one.

    Read-only and forgiving: no record, no checks and an unreadable file all
    give None, so the room renders without the panel rather than failing.
    """
    if not session_key:
        return None
    try:
        return qa_chat.last_checks(session_key)
    except Exception:
        return None


def room_body(csrf_token: str, notice: str = "", session_key: str | None = None,
              read_only: bool = False, chat_link: bool = False,
              can_act: bool = True,
              tenant_pack: dict | None = None,
              tenant_approvals: list | None = None,
              tenant_session: bool = False) -> str:
    """Render the approval room body.

    read_only marks a read-only rendering (no login, no controls). The public
    /demo now serves the static liquid-glass sample instead; the flag is kept
    for direct callers and any other read-only view. can_act is false
    for a tenant viewer on /portal: they may read the pack and the forecast,
    but the approve, hold and send controls belong to a director or owner.
    The POST routes still enforce the role server-side; this only keeps the
    controls off a viewer's screen.

    tenant_pack is the newest pack for a signed-in tenant, read from the
    tenant database. When it is present the room shows that pack and its
    tenant approvals, never the shared sample state.
    """
    if tenant_session and tenant_pack is None:
        # A tenant with no pack in the tenant database must not see the
        # shared sample pack. The room says so plainly and offers the paths
        # that exist.
        return (
            "<p class='eyebrow'>Tenant decision</p>"
            "<h1>No pack prepared for your tenant</h1>"
            "<p class='lede'>There is no pack in your tenant database yet. "
            "The sample pack is not shown for a tenant. When your ledger and "
            "forecast are loaded, a pack will appear here for your decision. "
            "No money has moved.</p>"
            "<p class='room-nav'><a href='/chat'>Chat with Qa</a>"
            " · <a href='/history'>Decision history</a>"
            " · <form method='post' action='/logout' class='inline-form'>"
            f"<input type='hidden' name='csrf_token' value='{_esc(csrf_token)}'>"
            "<button class='linklike' type='submit'>Sign out</button></form>"
            "</p>"
            + voice_ui.widget_html(csrf_token, signed_in=not read_only,
                                          readonly=read_only)
        )
    actions_visible = not read_only and can_act
    if tenant_pack is not None:
        state = None
        pack = _tenant_pack_data(tenant_pack)
        approvals = tenant_approvals or []
        status = tenant_status(pack, approvals)
        send_record = pack.get("_send")
        figures = pack["figures"]
        base = {
            "opening": "", "start_date": "",
            "lowest": figures["base_lowest"],
            "lowest_date": figures["base_lowest_date"],
            "first_negative_date": "",
        }
        late = {
            "lowest": figures["late_lowest"],
            "first_negative_date": figures["late_first_negative_date"],
        }
    else:
        try:
            state = load_state(session_key)
        except Exception as exc:  # corrupt state shown plainly, never faked
            state = None
            notice = notice or f"State could not be read: {type(exc).__name__}: {exc}"
        pack = latest_pack(state) if state else None
        status = pack_status(state, pack) if pack else ""
        send_record = (state or {}).get("sends", {}).get(pack["pack_id"]) if pack else None
        # Controls belong to a director or owner. A viewer reads the pack and the
        # forecast; the POST routes enforce the role server-side too.
        base = _forecast("base")
        late = _forecast("late_30")
    public_lede = (
        "<p class='lede'>Public sample room. Figures and any prepared "
        "sample pack are shown for reading only. Director approval stays "
        "behind login. No money has moved. Sending is simulated.</p>"
    )
    tenant_lede = (
        "<p class='lede'>Only the director can approve here. The agent cannot "
        "approve anything. No money has moved, and approval moves none. "
        "Sending is simulated.</p>"
    )
    if tenant_pack is not None:
        top_figures = (
            "<section class='top-figures'>"
            "<div><p class='label'>Lowest balance, base case</p>"
            f"<div class='big mono'>{_esc(base['lowest'])}</div>"
            f"<div class='big-sub mono'>{_esc(base['lowest_date'])}</div></div>"
            "<div><p class='label'>Late payment, below floor</p>"
            f"<div class='big mono'>{_esc(late['lowest'])}</div>"
            f"<p>First negative {_esc(late['first_negative_date'])}.</p></div>"
            "</section>"
            "<p class='helper'>These are the figures in the tenant's latest pack. "
            "The illustrative chart is not drawn for a tenant pack.</p>"
        )
        chart = ""
    else:
        top_figures = (
            "<section class='top-figures'>"
            "<div><p class='label'>Lowest balance, base case</p>"
            f"<div class='big mono'>{_esc(base['lowest'])}</div>"
            f"<div class='big-sub mono'>{_esc(base['lowest_date'])}</div></div>"
            "<div><p class='label'>Late payment, below floor</p>"
            f"<div class='big mono'>{_esc(late['lowest'])}</div>"
            f"<p>First negative {_esc(late['first_negative_date'])} if the "
            "AED 96,000 invoice pays 30 days late.</p></div></section>"
        )
        chart = (
            "<svg class='chart' viewBox='0 0 900 340' role='img' "
            "aria-label='Cash path, base solid, late payment dashed, floor at AED 0'>"
            "<defs><pattern id='hatch' width='8' height='8' patternUnits='userSpaceOnUse'>"
            "<path d='M0 8L8 0' stroke='#000'/></pattern></defs>"
            "<rect x='0' y='220' width='900' height='84' fill='url(#hatch)'/>"
            "<path d='M0 220H900' stroke='#000' stroke-width='3'/>"
            "<path d='M0 40 L540 140 L780 204 L900 204' fill='none' stroke='#000' stroke-width='8'/>"
            "<path d='M540 140 L780 304 L900 304' fill='none' stroke='#000' stroke-width='4' stroke-dasharray='10 8'/>"
            "<text x='0' y='24'>OPENING AED 145,000 · SOLID BASE AED 14,000</text><text x='500' y='96'>DASHED LATE AED -82,000</text>"
            "<text x='0' y='212'>FLOOR AED 0</text>"
            f"<text x='0' y='330'>{_esc(base['start_date'])}</text>"
            f"<text x='455' y='330'>{_esc(late['first_negative_date'])}</text>"
            f"<text x='745' y='330'>{_esc(base['lowest_date'])}</text></svg>"
        )
    parts = [
        f"<p class='eyebrow'>{_esc(SAMPLE_LABEL)}</p>",
        ("<p class='notice'>SAMPLE READ ONLY. No login. Nothing here can "
         "approve, reject, reset or send.</p>" if read_only else ""),
        "<h1>Know when cash hits the floor. Move the date.</h1>",
        public_lede if read_only else tenant_lede,
        ("<p><a href='/chat'>Chat with Qa</a></p>" if chat_link else ""),
        ("<p class='room-nav'><a href='/history'>Decision history</a>"
         + ("" if read_only else
            "<form method='post' action='/logout' class='inline-form'>"
            "<input type='hidden' name='csrf_token' value='" + _esc(csrf_token) + "'>"
            "<button class='linklike' type='submit'>Sign out</button></form>")
         + "</p>"),
        top_figures,
        chart,
    ]
    activity = (state or {}).get("agent_activity", []) if state else []
    if activity:
        rows = "".join(
            f"<li><span class='mono'>{_esc(e.get('at',''))}</span> "
            f"<strong>{_esc(e.get('action',''))}</strong> "
            f"{'ok' if e.get('ok') else 'refused'} {_esc(e.get('detail',''))} "
            f"<span class='mono'>{_esc(e.get('pack_id',''))}</span></li>"
            for e in activity[-6:]
        )
        last = activity[-1]
        prepare_entries = [e for e in activity if e.get("action") == "prepare"]
        model_entry = prepare_entries[-1] if prepare_entries else last
        connected = bool(model_entry.get("model_connected"))
        mock = bool(model_entry.get("model_mock"))
        lane = model_entry.get("model_lane") or (
            "Nous Portal Solar model lane connected. Model reasoning and "
            "draft only, deterministic Qafloor tools own every figure. "
            if connected else
            "Mock Solar response, model lane not connected. Reasoning and "
            "draft are mock proof only. Deterministic Qafloor tools own every figure. "
            if mock else
            "Qa deterministic harness connected to Qafloor tools. "
            "Nous model lane not connected. ")
        model_bits = ""
        if connected or mock:
            model_bits = (f"<p><strong>Qa reasoning:</strong> {_esc(model_entry.get('model_reasoning',''))}</p>"
                          f"<p><strong>Qa advisory draft:</strong> {_esc(model_entry.get('model_draft',''))}</p>"
                          f"<p class='helper'>Model: {_esc(model_entry.get('model_provider') or 'Nous Portal')}"
                          f" / {_esc(model_entry.get('model') or '')}</p>")
        parts.append(
            f"<section class='card'><p class='eyebrow'>{'Qa mock Solar, not connected' if mock else 'Qa agent connected'}</p>"
            "<h2>Qa last run</h2>"
            f"{model_bits}"
            f"<p>{lane}Qa prepares, director approves. Qa cannot approve. "
            "Tools: forecast, actions, prepare, simulate. No approve tool.</p>"
            f"<p>Last Qa run <span class='mono'>{_esc(model_entry.get('at',''))}</span> "
            f"Run <span class='mono'>{_esc(model_entry.get('run_id',''))}</span></p>"
            f"<ul>{rows}</ul></section>"
        )
    else:
        parts.append(
            "<section class='card'><p class='eyebrow'>Qa agent</p>"
            "<h2>No agent run recorded yet</h2><p>Qa worker runs on hosted "
            "startup and every 6 hours. Refresh shortly.</p></section>"
        )
    if notice:
        parts.append(f"<p class='notice'>{_esc(notice)}</p>")
    if pack is None:
        parts.append(
            "<section class='decision'><p class='eyebrow'>Director decision</p>"
            "<h2>No pack prepared yet</h2>"
            + ("<p>No sample pack is prepared in this public room yet. "
             "The sample forecast above is live from the verified demo "
             "case. Approval is not available here.</p></section>"
             if read_only else
             "<p>A pack is prepared by the CashFlow agent using the MCP "
             "tools run_forecast, list_actions and prepare_pack. When a "
             "pack exists it appears here for your decision. Nothing is "
             "shown until then.</p></section>")
        )
    else:
        if tenant_pack is not None:
            status = tenant_status(pack, approvals)
            send_record = pack.get("_send")
        else:
            status = pack_status(state, pack)
            send_record = (state or {}).get("sends", {}).get(pack["pack_id"])
        assumptions = "".join(
            f"<li>{_esc(a)}</li>" for a in pack["assumptions"]
        )
        metadata = ""
        if tenant_pack is not None:
            prepared_by = (pack.get("author") or pack.get("author_email")
                           or pack.get("db_created_by") or "Qa agent")
            prepared_at = (pack.get("created_at")
                           or pack.get("db_created_at_iso") or "")
            metadata = (
                f"<p class='mono'>Prepared by {_esc(prepared_by)} "
                f"at {_esc(prepared_at)} on {_esc(pack.get('host') or '')}</p>"
                + tenant_approvals_html(approvals)
            )
        parts.append(
            "<section class='decision'><p class='eyebrow'>Director decision</p>"
            f"<h2>{_esc(pack['figures']['action']['title'])}</h2>"
            f"<p class='mono'>Pack {_esc(pack['pack_id'])}</p>"
            f"<p>Status: <span class='status-chip'>{_esc(status)}</span></p>"
            + metadata
            + ("<p>Read only. Only a director or owner can approve or hold. "
               "Cost as shown. No money moves.</p>" if not actions_visible else
               "<p>Step 1 approve or hold. Step 2 simulated send, only after "
               "approval. Cost as shown. No money moves.</p>")
            + "<div class='decision-grid'><div>"
            f"{_figures_html(pack)}</div><div>"
            f"<h3>Authoritative pack draft, simulated send text</h3><p class='draft'>{_esc(pack['draft'])}</p>"
            f"<h3>Assumptions</h3><ul>{assumptions}</ul>"
            f"<p class='hash'>Content hash: <code>{_esc(pack.get('content_hash', ''))}</code></p>"
            + (f"<p class='receipt'>{_esc(send_record['receipt'])}</p>" if send_record else "")
            + ("" if not actions_visible else
               "<div class='actions'>"
               + _form("/room/approve", csrf_token, pack["pack_id"], "Approve move", "primary")
               + _form("/room/reject", csrf_token, pack["pack_id"], "Hold / reject", "plain")
               + (_form("/room/send", csrf_token, pack["pack_id"], "Simulated send", "plain")
                  if status == "Approved" else
                  "<form><button class='btn btn--plain' type='button' disabled>"
                  "Simulated send</button><p class='helper'>Available after "
                  "director approval.</p></form>")
               + "</div>")
            + "</div></div>"
            + ("" if not actions_visible else
               "<div class='sticky-actions'>"
               + _form("/room/approve", csrf_token, pack["pack_id"], "Approve move", "primary")
               + _form("/room/reject", csrf_token, pack["pack_id"], "Hold / reject", "plain")
               + "</div>")
            + "</section>"
        )
    checks = _last_checks(session_key)
    if checks and checks.get("checks"):
        parts.append(
            "<section class='card'><p class='eyebrow'>Fleet checks</p>"
            "<h2>Fleet reference checks (separate sample)</h2>"
            + checks_panel_html(checks)
            + "</section>"
        )
    if tenant_pack is not None:
        parts.append(
            "<section class='card card--quiet'><h2>Latest pack</h2>"
            f"<p>Base lowest {_esc(base['lowest'])} on "
            f"{_esc(base['lowest_date'])}. Approval and simulated sending "
            "leave the pack unchanged. No money has moved.</p></section>"
        )
    else:
        parts.append(
            "<section class='card card--quiet'><h2>Forecast rerun, base case</h2>"
            f"<p>Opening {_esc(base['opening'])} on {_esc(base['start_date'])}. "
            f"Lowest {_esc(base['lowest'])} on {_esc(base['lowest_date'])}. "
            "Approval and simulated sending leave this forecast unchanged. "
            "No money has moved.</p>"
            + ("" if not actions_visible else
               _form("/room/reset", csrf_token, "", "Reset sample state", "plain"))
            + "</section>"
        )
    return ("\n".join(parts)
            + voice_ui.widget_html(csrf_token, signed_in=not read_only,
                                          readonly=read_only))


def _form(action: str, csrf_token: str, pack_id: str, label: str, kind: str) -> str:
    pack_field = (
        f'<input type="hidden" name="pack_id" value="{_esc(pack_id)}">'
        if pack_id else ""
    )
    return (
        f'<form method="post" action="{action}">'
        f'<input type="hidden" name="csrf_token" value="{_esc(csrf_token)}">'
        f"{pack_field}"
        f'<button class="btn btn--{kind}" type="submit">{_esc(label)}</button>'
        "</form>"
    )
