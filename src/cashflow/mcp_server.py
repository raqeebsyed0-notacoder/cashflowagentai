"""CashFlow MCP server. Five tools, no approval tool.

Sample data for the forecast and pack tools; a customer book for
qfloor_recompute. Every figure comes from the timeline, demo case or
verification.recompute code. The agent using these tools cannot approve
anything: approval is written only by the separate director command
(cashflow.director_approve), a labelled stand-in for the portal, which
binds approval to pack_id plus content hash. simulate_send refuses
without that approval, refuses if the pack changed after approval, and
works once.

qfloor_recompute takes a customer book path and an area and returns the
engine figure for that area with the rows it came from. It computes no
number itself and never falls back to sample data.

State (packs, approvals, sends) lives in a runtime JSON file, default
data/mcp_state.json in the repo, overridable with CASHFLOW_MCP_STATE_FILE.
The state file is director territory and unsigned: anyone with write
access to it can forge an approval. That is accepted for this sample data
prototype only, it is not production and approval here is not tamper
proof. A portal with authenticated director identity replaces it before
real data. State writes hold a file lock and the file is saved 0600 where
the OS allows.

Every tool call that reaches tool code, refusal, approval and simulated
send is appended to the existing hash chained audit trail. Unhandled
errors inside a tool become logged refusals, not crashes. Argument
validation failures raised by the MCP SDK happen before tool code runs
and are not audit logged.
"""

from __future__ import annotations

import fcntl
import functools
import hashlib
import json
import os
import socket
import uuid
from decimal import Decimal
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import demo_case
from .analysis.vat import DEFAULT_VAT_RATE, vat_breakdown_inclusive
from .audit import AuditTrail, default_audit_path
from .qfloor_book import recompute_book
from .timeline import early_collection

__all__ = [
    "mcp", "main", "state_path", "resolve_state_path",
    "load_state", "save_state", "state_lock",
    "audit_log", "env_session_key",
]

SCENARIOS = {
    "base": "base",
    "late_30": "large_invoice_30_days_late",
    "early_2pct": "early_payment_2_percent",
}
DIRECTOR_CAP_PERCENT = demo_case.DIRECTOR_CAP_PERCENT
SAMPLE_LABEL = "Sample data, simulated sending"


def aed(fils: int) -> str:
    sign = "-" if fils < 0 else ""
    whole, rem = divmod(abs(fils), 100)
    return f"AED {sign}{whole:,}.{rem:02d}"


INVOICE_ID = demo_case.LARGE_INVOICE.invoice_id
INVOICE_TOTAL = aed(demo_case.LARGE_INVOICE.total_fils)
DUE_DATE = demo_case.LARGE_INVOICE_DUE_DATE.isoformat()
EARLY_DATE = demo_case.EARLY_PAYMENT_DATE.isoformat()
CONFIRM_BY_DATE = demo_case.CONFIRMATION_DEADLINE_DATE.isoformat()
CAP_TEXT = f"{DIRECTOR_CAP_PERCENT} percent"


def resolve_state_path(session_key: str | None = None) -> Path:
    """Single resolution point for state files.

    No session key means the default shared MCP state file, unchanged.
    A session key selects its own file beside the default, so one judge
    session cannot see or reset another session's packs.
    """
    override = os.environ.get("CASHFLOW_MCP_STATE_FILE")
    if override:
        base = Path(override)
    else:
        repo_root = Path(__file__).resolve().parents[2]
        base = repo_root / "data" / "mcp_state.json"
    if session_key is None:
        return base
    safe = "".join(c for c in session_key if c.isalnum() or c in "-_")[:64]
    if not safe:
        return base
    return base.parent / f"{base.stem}.{safe}{base.suffix}"


def env_session_key() -> str | None:
    """Per-instance session key from CASHFLOW_SESSION_KEY, else None.

    Hosted deployment sets one key per judge instance for both the MCP
    process and the portal, so prepare_pack and the approval room read
    and write the same isolated state file. Unset keeps local default.
    """
    value = os.environ.get("CASHFLOW_SESSION_KEY", "").strip()
    return value or None


def state_path() -> Path:
    return resolve_state_path(env_session_key())


def load_state(session_key: str | None = None) -> dict:
    path = resolve_state_path(session_key)
    if not path.exists():
        return {"packs": {}, "approvals": {}, "sends": {}, "rejections": {}, "agent_activity": []}
    state = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state, dict) or any(
        not isinstance(state.get(key), dict)
        for key in ("packs", "approvals", "sends")
    ):
        raise ValueError(
            "State file is corrupt: expected packs, approvals and sends objects."
        )
    state.setdefault("rejections", {})
    state.setdefault("agent_activity", [])
    return state


def save_state(state: dict, session_key: str | None = None) -> None:
    path = resolve_state_path(session_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        if tmp.exists():
            tmp.unlink()


@contextmanager
def state_lock(session_key: str | None = None):
    """Exclusive file lock around load, modify, save of the state file.

    Linux demo scope, stdlib fcntl flock on a lock file beside the state.
    """
    path = resolve_state_path(session_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = Path(str(path) + ".lock")
    with open(lock_path, "a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def audit_log(tool: str, outcome: str, **extra) -> None:
    tenant_id = str(extra.pop("tenant_id", "") or "")
    author = str(extra.pop("author", "") or "")
    host = str(extra.pop("host", "") or "")
    AuditTrail(default_audit_path()).append(
        kind="mcp_tool_call", by="cashflow-mcp", detail=outcome, tool=tool,
        tenant_id=tenant_id, author=author, host=host, **extra
    )


def _source_rows(scenario: str) -> list[dict]:
    rows = [
        {
            "date": when.isoformat(),
            "label": label,
            "amount_fils": amount * demo_case.AED,
            "amount": aed(amount * demo_case.AED),
            "source_id": source_id,
        }
        for when, amount, label, source_id in demo_case._LEDGER
    ]
    invoice = demo_case.LARGE_INVOICE
    due = demo_case.START_DATE + timedelta(days=invoice.due_day)
    if scenario == "base":
        rows.append(_invoice_row(due, invoice.total_fils, f"{INVOICE_ID} collected"))
    elif scenario == "late_30":
        rows.append(_invoice_row(due + timedelta(days=demo_case.LATE_DAYS), invoice.total_fils,
                                 f"{INVOICE_ID} collected {demo_case.LATE_DAYS} days late"))
    elif scenario == "early_2pct":
        offer = early_collection(
            invoice,
            pay_day=(demo_case.EARLY_PAYMENT_DATE - demo_case.START_DATE).days,
            discount_percent=DIRECTOR_CAP_PERCENT,
            cap_percent=DIRECTOR_CAP_PERCENT,
        )
        rows.append(_invoice_row(demo_case.EARLY_PAYMENT_DATE, offer.receipt_fils,
                                 f"{INVOICE_ID} paid early at {CAP_TEXT} discount"))
    return sorted(rows, key=lambda r: r["date"])


def _invoice_row(when: date, fils: int, label: str) -> dict:
    return {
        "date": when.isoformat(),
        "label": label,
        "amount_fils": fils,
        "amount": aed(fils),
        "source_id": INVOICE_ID,
    }


def _forecast(scenario: str) -> dict:
    result = demo_case.build_demo_timeline(SCENARIOS[scenario])
    return {
        "ok": True,
        "scenario": scenario,
        "sample_data": True,
        "label": SAMPLE_LABEL,
        "opening_fils": demo_case.OPENING_FILS,
        "opening": aed(demo_case.OPENING_FILS),
        "start_date": demo_case.START_DATE.isoformat(),
        "first_negative_date": (
            result.first_negative_date.isoformat()
            if result.first_negative_date
            else None
        ),
        "lowest_fils": result.lowest_fils,
        "lowest": aed(result.lowest_fils),
        "lowest_date": result.lowest_date.isoformat(),
        "source_rows": _source_rows(scenario),
    }


def _actions() -> list[dict]:
    base = demo_case.build_demo_timeline("base")
    late = demo_case.build_demo_timeline("large_invoice_30_days_late")
    early = demo_case.build_demo_timeline("early_payment_2_percent")
    offer = early_collection(
        demo_case.LARGE_INVOICE,
        pay_day=(demo_case.EARLY_PAYMENT_DATE - demo_case.START_DATE).days,
        discount_percent=DIRECTOR_CAP_PERCENT,
        cap_percent=DIRECTOR_CAP_PERCENT,
    )
    return [
        {
            "action_id": "confirm_payment_date",
            "title": f"Confirm the {INVOICE_TOTAL} payment date with the customer",
            "cost_fils": 0,
            "cost": aed(0),
            "receipt_fils": demo_case.LARGE_INVOICE.total_fils,
            "lowest_fils": base.lowest_fils,
            "lowest": aed(base.lowest_fils),
            "lowest_date": base.lowest_date.isoformat(),
            "effect": (
                "No discount cost. This gives early warning only and "
                "prevents no shortfall by itself. Confirming a date does "
                "not protect against late payment. If the invoice still "
                f"arrives {demo_case.LATE_DAYS} days late, cash first goes "
                f"negative on {late.first_negative_date.isoformat()} and "
                f"bottoms at {aed(late.lowest_fils)}. If the customer has "
                f"not confirmed by {CONFIRM_BY_DATE}, ask the director to "
                f"decide on the {CAP_TEXT} offer before {EARLY_DATE}."
            ),
            "depends_on": (
                f"Customer confirming by {CONFIRM_BY_DATE} and then paying "
                f"on {DUE_DATE}. No confirmation by {CONFIRM_BY_DATE} "
                f"escalates to a director decision on the {CAP_TEXT} offer "
                f"before {EARLY_DATE}."
            ),
        },
        {
            "action_id": "offer_early_payment_2pct",
            "title": f"Offer {CAP_TEXT} discount for payment on {EARLY_DATE}",
            "cost_fils": offer.discount_fils,
            "cost": aed(offer.discount_fils),
            "receipt_fils": offer.receipt_fils,
            "receipt": aed(offer.receipt_fils),
            "discount_percent": str(DIRECTOR_CAP_PERCENT),
            "director_cap_percent": str(DIRECTOR_CAP_PERCENT),
            "lowest_fils": early.lowest_fils,
            "lowest": aed(early.lowest_fils),
            "lowest_date": early.lowest_date.isoformat(),
            "effect": (
                f"Costs {aed(offer.discount_fils)}. In the base case it buys "
                f"nothing: the lowest balance falls from {aed(base.lowest_fils)} "
                f"to {aed(early.lowest_fils)}. It protects against the late "
                f"case, first negative {late.first_negative_date.isoformat()} "
                f"and lowest {aed(late.lowest_fils)}, only if the customer "
                "accepts and pays early."
            ),
            "depends_on": f"Customer accepting the offer and paying on {EARLY_DATE}.",
        },
    ]


def _content_hash(pack: dict) -> str:
    material = {
        key: pack[key]
        for key in ("pack_id", "action_id", "figures", "draft", "assumptions", "label")
    }
    canonical = json.dumps(material, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _refusal(tool: str, reason: str, **extra) -> dict:
    audit_log(tool, "refused", reason=reason, **extra)
    return {"ok": False, "refused": True, "reason": reason, "label": SAMPLE_LABEL}


def _guarded(tool: str):
    """Unhandled tool errors become audit logged refusals, never crashes."""

    def wrap(fn):
        @functools.wraps(fn)
        def inner(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except Exception as exc:  # corrupt state, missing keys, IO errors
                reason = f"Refused: {type(exc).__name__}: {exc}"
                try:
                    audit_log(tool, "refused", reason=reason)
                except Exception:
                    pass  # audit itself failing must not crash the tool
                return {
                    "ok": False, "refused": True, "reason": reason,
                    "label": SAMPLE_LABEL,
                }

        return inner

    return wrap


mcp = MCPServer(
    "cashflow",
    instructions=(
        "CashFlow review tools over invented sample data. Figures come from "
        "code. You cannot approve anything. Sending is simulated only."
    ),
)


@mcp.tool()
@_guarded("run_forecast")
def run_forecast(scenario: str) -> dict:
    """Run one fixed demo scenario: base, late_30 or early_2pct."""
    if scenario not in SCENARIOS:
        return _refusal(
            "run_forecast",
            f"Unknown scenario {scenario!r}. Use base, late_30 or early_2pct.",
            scenario=scenario,
        )
    result = _forecast(scenario)
    audit_log(
        "run_forecast", "ok", scenario=scenario,
        lowest_fils=result["lowest_fils"], lowest_date=result["lowest_date"],
    )
    return result


@mcp.tool()
@_guarded("list_actions")
def list_actions() -> dict:
    """Allowed actions inside the director discount cap, with cost and effect."""
    actions = _actions()
    audit_log("list_actions", "ok", action_ids=[a["action_id"] for a in actions])
    return {
        "ok": True,
        "sample_data": True,
        "label": SAMPLE_LABEL,
        "director_cap_percent": str(DIRECTOR_CAP_PERCENT),
        "actions": actions,
    }


def _book_ref(book_path: str) -> str:
    """A short reference to the book for the audit trail, never the path."""
    return hashlib.sha256(str(book_path).encode("utf-8")).hexdigest()[:16]


@mcp.tool()
@_guarded("qfloor_recompute")
def qfloor_recompute(book_path: str, area: str) -> dict:
    """Recompute one figure area for a customer book through the engine.

    book_path is the customer's book file; area is one of cash_position,
    receivables, payables, margin, risk, forecast or decision_approval_point.
    Every number comes from verification over that book's rows, and the result
    carries the rows the figure was computed from. A book missing an input is
    refused with the reason, never answered with a default figure.
    """
    result = recompute_book(book_path, area)
    if result.get("ok"):
        audit_log(
            "qfloor_recompute", "ok",
            area=area, book_ref=_book_ref(book_path),
            rows=result.get("book", {}).get("rows"),
        )
    else:
        audit_log(
            "qfloor_recompute", "refused",
            area=area, book_ref=_book_ref(book_path), reason=result.get("reason", ""),
        )
    return result


@mcp.tool()
@_guarded("prepare_pack")
def prepare_pack(action_id: str, session_key: str | None = None,
                 tenant_id: str | None = None,
                 actor: dict | None = None) -> dict:
    """Prepare an approval pack for one action. This does not approve or send.

    For a tenant the pack is also written to the tenant database, which is
    the source of truth for tenant packs. The pack carries its creation time,
    author and host; those fields do not change its content hash.
    """
    actions = {a["action_id"]: a for a in _actions()}
    if action_id not in actions:
        return _refusal(
            "prepare_pack", f"Unknown action_id {action_id!r}.", action_id=action_id
        )
    action = actions[action_id]
    base = _forecast("base")
    late = _forecast("late_30")
    figures = {
        "action": action,
        "base_lowest_fils": base["lowest_fils"],
        "base_lowest": base["lowest"],
        "base_lowest_date": base["lowest_date"],
        "late_first_negative_date": late["first_negative_date"],
        "late_lowest_fils": late["lowest_fils"],
        "late_lowest": late["lowest"],
    }
    # VAT is shown as a breakdown of the invoice total, which is treated as
    # VAT-inclusive so the cash figure stays the invoice total. The rate is a
    # parameter with a default; the founder has not ruled the law.
    invoice_vat = vat_breakdown_inclusive(
        Decimal(demo_case.LARGE_INVOICE.total_fils) / 100,
        DEFAULT_VAT_RATE, "AED",
    )
    invoice_net_fils = int((invoice_vat.net * 100).to_integral_value())
    invoice_vat_fils = int((invoice_vat.vat * 100).to_integral_value())
    invoice_gross_fils = int((invoice_vat.gross * 100).to_integral_value())
    figures.update({
        "invoice_vat_rate": float(invoice_vat.rate),
        "invoice_net_fils": invoice_net_fils,
        "invoice_vat_fils": invoice_vat_fils,
        "invoice_gross_fils": invoice_gross_fils,
    })
    if action_id == "offer_early_payment_2pct":
        draft = (
            f"Dear customer, if you can pay invoice {INVOICE_ID} of "
            f"{INVOICE_TOTAL} on {EARLY_DATE} instead of {DUE_DATE}, we "
            f"will apply a {CAP_TEXT} "
            f"discount of {aed(action['cost_fils'])}, so you would pay "
            f"{aed(action['receipt_fils'])}. Please confirm if this works for "
            "you. Sample data, simulated sending."
        )
    else:
        draft = (
            f"Dear customer, please confirm by {CONFIRM_BY_DATE} that "
            f"invoice {INVOICE_ID} of {INVOICE_TOTAL} will be paid on "
            f"{DUE_DATE} as agreed. Your confirmation gives us early "
            "warning to plan payroll and rent. Sample data, simulated "
            "sending."
        )
    pack = {
        "pack_id": f"pack-{uuid.uuid4().hex[:12]}",
        "action_id": action_id,
        "figures": figures,
        "draft": draft,
        "assumptions": [
            "Invented sample data only.",
            f"Director discount cap is {CAP_TEXT}.",
            "Nothing is sent for real. Sending is simulated after approval.",
            f"Invoice {INVOICE_ID} is shown VAT-inclusive at the default "
            f"5 percent UAE rate: net {aed(invoice_net_fils)}, VAT "
            f"{aed(invoice_vat_fils)}, gross {aed(invoice_gross_fils)}. The "
            "founder has not ruled the law; this is a display breakdown, "
            "not a tax determination.",
        ] + (
            [
                "Confirming a date gives early warning only and prevents "
                "no shortfall by itself.",
                f"If the customer has not confirmed by {CONFIRM_BY_DATE}, "
                f"ask the director to decide on the {CAP_TEXT} offer "
                f"before {EARLY_DATE}.",
            ]
            if action_id == "confirm_payment_date"
            else []
        ),
        "label": SAMPLE_LABEL,
    }
    pack["content_hash"] = _content_hash(pack)
    pack["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if isinstance(actor, dict):
        author = actor.get("email") or actor.get("name") or "Qa agent"
    elif isinstance(actor, str) and actor:
        author = actor
    else:
        author = "Qa agent"
    pack["author"] = author
    pack["author_email"] = author
    pack["host"] = socket.gethostname()
    session_key = session_key or env_session_key()
    with state_lock(session_key):
        state = load_state(session_key)
        state["packs"][pack["pack_id"]] = pack
        save_state(state, session_key)
    if tenant_id:
        # The tenant database is the source of truth for a tenant pack. A
        # failure is a refusal, never a silent fallback to the JSON state.
        if isinstance(actor, dict):
            actor_id = actor.get("user_id") or actor.get("email") or ""
        elif isinstance(actor, str):
            actor_id = actor
        else:
            actor_id = ""
        try:
            from .paths import tenant_db_path
            from .tenancy import TenantStore

            store = TenantStore(tenant_db_path())
            try:
                store.create_pack(
                    tenant_id,
                    title=str(pack["figures"]["action"].get("title") or action_id),
                    data=pack,
                    created_by=actor_id or None,
                )
            finally:
                store.close()
        except Exception as exc:
            audit_log(
                "prepare_pack", "refused", action_id=action_id,
                pack_id=pack["pack_id"],
                reason=f"tenant database write failed: {type(exc).__name__}: {exc}",
                tenant_id=tenant_id, author=pack["author"], host=pack["host"],
            )
            return {
                "ok": False, "refused": True,
                "reason": f"The pack could not be written to the tenant database "
                          f"({type(exc).__name__}). Nothing was approved or sent.",
                "label": SAMPLE_LABEL,
            }
    audit_log(
        "prepare_pack", "ok", action_id=action_id,
        pack_id=pack["pack_id"], content_hash=pack["content_hash"],
        tenant_id=tenant_id or "", author=pack["author"], host=pack["host"],
    )
    return {"ok": True, **pack}


@mcp.tool()
@_guarded("simulate_send")
def simulate_send(pack_id: str) -> dict:
    """Simulated send of an approved pack. Refuses without director approval."""
    return _simulate_send(pack_id, env_session_key())


def _simulate_send(pack_id: str, session_key: str | None = None,
                   actor_fields: dict | None = None,
                   tenant_id: str | None = None) -> dict:
    if tenant_id:
        # A tenant's approved pack lives in the tenant database, not the MCP
        # JSON state. The approval, its content hash and the send receipt all
        # land there and in the tenant audit log.
        from .paths import tenant_db_path
        from .tenancy import TenantStore

        store = TenantStore(tenant_db_path())
        try:
            pack = store.get_pack(tenant_id, pack_id)
            if pack is None:
                return _refusal(
                    "simulate_send", "Unknown pack_id. Nothing sent.",
                    pack_id=pack_id, tenant_id=tenant_id)
            approvals = [a for a in store.list_approvals(tenant_id)
                         if str(a.get("pack_id") or "") == str(pack_id)
                         and a.get("decision") == "approved"]
            if not approvals:
                return _refusal(
                    "simulate_send",
                    "No director approval for this pack. The agent cannot approve.",
                    pack_id=pack_id, tenant_id=tenant_id)
            if str(approvals[-1].get("content_hash") or "") != str(pack.get("content_hash") or ""):
                return _refusal(
                    "simulate_send",
                    "Pack changed after approval. Nothing sent.",
                    pack_id=pack_id, tenant_id=tenant_id)
            if pack.get("_send"):
                return _refusal(
                    "simulate_send", "Pack already sent. Simulated sending works once.",
                    pack_id=pack_id, tenant_id=tenant_id)
            who = ((actor_fields or {}).get("actor_email")
                   or (actor_fields or {}).get("actor") or "director")
            receipt = (f"Simulated send receipt for {pack_id}. {SAMPLE_LABEL}. "
                       "Nothing was sent for real.")
            store.update_pack(tenant_id, pack_id, pack, actor=who, receipt=receipt)
        finally:
            store.close()
        audit_log(
            "simulate_send", "ok", pack_id=pack_id,
            content_hash=pack.get("content_hash"), simulated=True,
            tenant_id=tenant_id, author=who, host=socket.gethostname(),
        )
        return {
            "ok": True,
            "pack_id": pack_id,
            "content_hash": pack.get("content_hash"),
            "receipt": receipt,
            "label": SAMPLE_LABEL,
        }
    with state_lock(session_key):
        state = load_state(session_key)
        pack = state["packs"].get(pack_id)
        if pack is None:
            return _refusal("simulate_send", f"Unknown pack_id {pack_id!r}.", pack_id=pack_id)
        if pack_id in state["sends"]:
            return _refusal(
                "simulate_send", "Pack already sent. Simulated sending works once.",
                pack_id=pack_id,
            )
        if pack_id in state.get("rejections", {}):
            return _refusal(
                "simulate_send",
                "Pack was rejected by the director. Nothing sent.",
                pack_id=pack_id,
            )
        approval = state["approvals"].get(pack_id)
        if approval is None:
            return _refusal(
                "simulate_send",
                "No director approval for this pack. The agent cannot approve.",
                pack_id=pack_id,
            )
        current_hash = _content_hash(pack)
        if current_hash != approval.get("content_hash") or pack.get("content_hash") != current_hash:
            return _refusal(
                "simulate_send",
                "Pack changed after approval. Approval no longer matches content hash.",
                pack_id=pack_id,
            )
        receipt = (
            f"Simulated send receipt for {pack_id}. {SAMPLE_LABEL}. "
            "Nothing was sent for real."
        )
        state["sends"][pack_id] = {"receipt": receipt, "content_hash": current_hash}
        save_state(state, session_key)
        audit_log(
            "simulate_send", "ok", pack_id=pack_id, content_hash=current_hash,
            simulated=True, **(actor_fields or {}),
        )
        return {
            "ok": True,
            "pack_id": pack_id,
            "content_hash": current_hash,
            "receipt": receipt,
            "label": SAMPLE_LABEL,
        }


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()


def record_agent_activity(action: str, result: dict, session_key: str | None = None, run_id: str = "", model_meta: dict | None = None) -> None:
    """Visible Qa activity for portal/demo. No secrets, figures from tools."""
    from datetime import datetime, timezone
    meta = model_meta or {}
    model_name = str(meta.get("model") or "")
    provider = str(meta.get("provider") or "")
    mock = bool(meta.get("mock")) and bool(model_name)
    connected = bool(meta.get("connected")) and not mock and bool(model_name)
    if not meta:
        lane = "deterministic harness, Nous model lane not connected"
    elif connected:
        lane = f"{provider or 'Nous Portal'} model lane connected ({model_name})"
    elif mock:
        lane = f"Mock response, model lane not connected ({model_name})"
    else:
        lane = "deterministic harness, model lane not connected"
    def clean(value, limit):
        text = " ".join(str(value or "").split())[:limit]
        return "" if any(ch.isdigit() for ch in text) else text
    reasoning = clean(meta.get("reasoning"), 600) if (connected or mock) else ""
    draft = clean(meta.get("draft"), 900) if (connected or mock) else ""
    connected = bool(connected and reasoning and draft)
    mock = bool(mock and reasoning and draft)
    entry = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "actor": ("Qa agent" if connected else ("Qa mock, not connected" if mock else "Qa deterministic harness")),
        "run_id": run_id,
        "model_lane": lane,
        "model_connected": connected, "model_mock": mock,
        "model": model_name if (connected or mock) else "",
        "model_provider": provider,
        "model_reasoning": reasoning, "model_draft": draft,
        "tools": ["forecast","actions","prepare","simulate"],
        "action": action,
        "ok": bool(result.get("ok")),
        "pack_id": result.get("pack_id", ""),
        "content_hash": result.get("content_hash", ""),
        "detail": result.get("lowest", "") or result.get("reason", ""),
    }
    session_key = session_key or env_session_key()
    with state_lock(session_key):
        state = load_state(session_key)
        state["agent_activity"] = (state.get("agent_activity", []) + [entry])[-20:]
        save_state(state, session_key)
