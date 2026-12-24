"""Portal approval room over the MCP pack state. Item 1 only.

Same packs, same content hash, same state file as cashflow.mcp_server.
The director approves or rejects by click in the portal. The agent has
no approval tool and no route here runs an agent. A pack is prepared by
the existing MCP tools; if none exists the room says so plainly.

Sample data only, simulated sending only, no money moves.
"""

from __future__ import annotations

import html
from pathlib import Path

from .. import demo_case, mcp_server
from ..mcp_server import _content_hash, _forecast, audit_log, load_state, save_state, state_lock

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


def approve_pack(pack_id: str, session_key: str | None = None) -> tuple[bool, str]:
    with state_lock(session_key):
        state = load_state(session_key)
        pack = state["packs"].get(pack_id)
        if pack is None:
            audit_log("portal_approve", "refused", pack_id=pack_id, reason="unknown pack")
            return False, "Unknown pack. Nothing approved."
        if pack_id in state.get("rejections", {}):
            return False, "Pack was rejected. Nothing approved."
        if pack_id in state["approvals"]:
            return False, "Pack already approved."
        content_hash = _content_hash(pack)
        if pack.get("content_hash") != content_hash:
            audit_log("portal_approve", "refused", pack_id=pack_id,
                      reason="pack hash mismatch")
            return False, "Pack content does not match its stored hash. Nothing approved."
        state["approvals"][pack_id] = {
            "content_hash": content_hash,
            "approved_by": "director (portal)",
        }
        save_state(state, session_key)
        audit_log("portal_approve", "ok", pack_id=pack_id, content_hash=content_hash)
        return True, f"Approved {pack_id} at content hash {content_hash}."


def reject_pack(pack_id: str, session_key: str | None = None) -> tuple[bool, str]:
    with state_lock(session_key):
        state = load_state(session_key)
        pack = state["packs"].get(pack_id)
        if pack is None:
            audit_log("portal_reject", "refused", pack_id=pack_id, reason="unknown pack")
            return False, "Unknown pack. Nothing rejected."
        if pack_id in state["sends"]:
            return False, "Pack already sent (simulated). Rejection changes nothing."
        state.setdefault("rejections", {})[pack_id] = {
            "content_hash": _content_hash(pack),
            "rejected_by": "director (portal)",
        }
        state["approvals"].pop(pack_id, None)
        save_state(state, session_key)
        audit_log("portal_reject", "ok", pack_id=pack_id)
        return True, f"Rejected {pack_id}. Nothing was executed."


def send_pack(pack_id: str, session_key: str | None = None) -> tuple[bool, str]:
    """Simulated send through the same code the MCP tool uses."""
    result = mcp_server._simulate_send(pack_id, session_key)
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


def room_body(csrf_token: str, notice: str = "", session_key: str | None = None) -> str:
    try:
        state = load_state(session_key)
    except Exception as exc:  # corrupt state shown plainly, never faked
        state = None
        notice = notice or f"State could not be read: {type(exc).__name__}: {exc}"
    pack = latest_pack(state) if state else None
    base = _forecast("base")
    parts = [
        f"<p class='label'>{_esc(SAMPLE_LABEL)}</p>",
        "<h1>Director approval room</h1>",
        "<p>Only a director click here can approve. The agent cannot "
        "approve anything. No money has moved, and approval moves none. "
        "Sending is simulated.</p>",
    ]
    if notice:
        parts.append(f"<p class='notice'>{_esc(notice)}</p>")
    if pack is None:
        parts.append(
            "<section class='card'><h2>No pack prepared yet</h2>"
            "<p>A pack is prepared by the CashFlow agent using the MCP "
            "tools run_forecast, list_actions and prepare_pack. When a "
            "pack exists it appears here for your decision. Nothing is "
            "shown until then.</p></section>"
        )
    else:
        status = pack_status(state, pack)
        assumptions = "".join(
            f"<li>{_esc(a)}</li>" for a in pack["assumptions"]
        )
        send_record = state.get("sends", {}).get(pack["pack_id"])
        parts.append(
            "<section class='card'>"
            f"<h2>Pack {_esc(pack['pack_id'])}</h2>"
            f"<p>Status: <strong>{_esc(status)}</strong></p>"
            f"{_figures_html(pack)}"
            f"<h3>Draft message</h3><p class='draft'>{_esc(pack['draft'])}</p>"
            f"<h3>Assumptions</h3><ul>{assumptions}</ul>"
            f"<p class='hash'>Content hash: <code>{_esc(pack.get('content_hash', ''))}</code></p>"
            + (f"<p class='receipt'>{_esc(send_record['receipt'])}</p>" if send_record else "")
            + "<div class='actions'>"
            + _form("/room/approve", csrf_token, pack["pack_id"], "Approve", "primary")
            + _form("/room/reject", csrf_token, pack["pack_id"], "Reject", "plain")
            + _form("/room/send", csrf_token, pack["pack_id"], "Simulated send", "plain")
            + "</div></section>"
        )
    parts.append(
        "<section class='card'><h2>Forecast rerun, base case</h2>"
        f"<p>Opening {_esc(base['opening'])} on {_esc(base['start_date'])}. "
        f"Lowest {_esc(base['lowest'])} on {_esc(base['lowest_date'])}. "
        "Approval and simulated sending leave this forecast unchanged. "
        "No money has moved.</p>"
        + _form("/room/reset", csrf_token, "", "Reset sample state", "plain")
        + "</section>"
    )
    return "\n".join(parts)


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
