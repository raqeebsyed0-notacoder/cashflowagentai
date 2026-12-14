"""CashFlowEngine approval screen.

A stdlib-only web surface over the in-process invoice lifecycle engine
(`src/cashflow`). The page shows the sample draft and the dynamic discount;
the manager approves or rejects; the decision is **saved** (persisted to
`data/approvals.json`) and **shown back** on the next render of the screen.

Routes
------
GET  /approval/<invoice_id>    show the sample draft + discount + approve/reject form
POST /approval/<invoice_id>    decision=approve|reject  (saved; state re-rendered)
GET  /static/style.css         the page stylesheet

The engine keeps everything in memory (no DB, no network). The only on-disk
state is the approvals receipt written by this page.

Run
---
    python3 src/cashflow/web/app.py            # http://127.0.0.1:8123
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

# --- repository layout (this file sits at src/cashflow/web/app.py) -------------
APP_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = APP_DIR / "templates"
STATIC_DIR = APP_DIR / "static"
REPO_ROOT = APP_DIR.parent.parent.parent          # repo/
SRC_ROOT = REPO_ROOT / "src"
sys.path.insert(0, str(SRC_ROOT))

from cashflow import CashFlowEngine, PaymentGuardError, sample_invoice  # noqa: E402
from cashflow.models import InvariantError  # noqa: E402
from cashflow.discount import compute_dynamic_discount  # noqa: E402
from cashflow.gulf import render_draft  # noqa: E402
from cashflow.models import Status  # noqa: E402

ALLOWED_DECISIONS = ("approve", "reject")
DEFAULT_PORT = 8123

# Decision form re-rendered after an approval decision is saved.
DECISION_FORM_HTML = """
    <form class="decision-form" method="post" action="/approval/@INVOICE_ID@">
      <p class="form-text">Approve the invoice so it can be dispatched for payment, or reject it.
      The decision is saved with this screen and re-shown below.</p>

      <div class="decision-group">
        <label class="pill">
          <input type="radio" name="decision" value="approve" checked>
          <span>Approve <small>send to dispatch</small></span>
        </label>
        <label class="pill">
          <input type="radio" name="decision" value="reject">
          <span>Reject <small>never dispatched</small></span>
        </label>
      </div>

      <div class="form-actions">
        <input class="field" type="text" name="by" value="@BY@" hidden>
        <button class="btn btn--primary" type="submit">Save decision</button>
        <p class="form-hint">Decision saved to <code>data/approvals.json</code> and shown back on the next render.</p>
      </div>
    </form>
  """

# --------------------------------------------------------------------------- #
# persistence (stdlib json, atomic write)
# --------------------------------------------------------------------------- #
class ApprovalStore:
    """Persists one receipt per invoice: the saved decision and the resulting
    approval state change, e.g. PENDING_APPROVAL -> APPROVED."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._records: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            self._records = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            self._records = {}

    def save(self, invoice_id: str, record: dict) -> None:
        self._records[invoice_id] = record
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(
            dir=str(self.path.parent), prefix=".approvals-", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._records, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)  # atomic on POSIX
        except BaseException:  # noqa: BLE001
            try:
                os.unlink(tmp)
            except OSError:  # noqa: BLE001
                pass
            raise

    def get(self, invoice_id: str) -> dict | None:
        return self._records.get(invoice_id)


# --------------------------------------------------------------------------- #
# session: one engine + one sample invoice + the persistence store
# --------------------------------------------------------------------------- #
class AppraisalSession:
    def __init__(self, approvals_file: Path) -> None:
        self.engine = CashFlowEngine()
        self.invoice = sample_invoice()
        self.store = ApprovalStore(approvals_file)
        self._ensure_base_state()
        self._restore_saved_decision()
        self._decided = False
        self._lock = threading.Lock()

    # -- lifecycle ---------------------------------------------------------- #
    def _ensure_base_state(self) -> None:
        """Drive the sample invoice through ingest -> risk -> draft -> hold so
        the screen always shows a PENDING_APPROVAL invoice with a real draft,
        the dynamic discount and the net amount. Idempotent: the engine is a
        plain in-memory object and this session is created once per server
        start, so the guard only matters across restart/reload cycles."""
        if self.invoice.id in self.engine.invoices:
            return
        self.engine.ingest(self.invoice)
        self.engine.risk_score(self.invoice, today=date.today())
        self.engine.draft(self.invoice, today=date.today())
        self.engine.hold(self.invoice)

    def _restore_saved_decision(self) -> None:
        rec = self.store.get(self.invoice.id)
        if rec and rec.get("status") in (Status.APPROVED, Status.REJECTED):
            self.invoice.status = rec["status"]
            self.invoice.approved_by = rec.get("approved_by", "")

    def decide(self, decision: str, by: str) -> dict:
        """Run the approval, persist the receipt, and return the rendered record."""
        invoice = self.invoice
        if decision == "approve":
            self.engine.approve(invoice, by=by)
        else:
            self.engine.reject(invoice, by=by)

        rec = {
            "decision": decision,
            "status": invoice.status,
            "approved_by": by,
            "at": _now(),
            "audit": [
                entry
                for entry in self.engine.audit
                if entry["to"] in (Status.APPROVED, Status.REJECTED)
            ],
        }
        self.store.save(invoice.id, rec)
        return rec


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


# --------------------------------------------------------------------------- #
# template rendering
# --------------------------------------------------------------------------- #
def render_template(name: str, **ctx) -> str:
    raw = (TEMPLATES_DIR / name).read_text(encoding="utf-8")
    # Repeatedly replace @TOKEN@ patterns until stable, to handle cases where
    # a value inserted by a later key contains @EARLIER_KEY@ patterns (e.g.
    # DECISION_FORM_HTML with @INVOICE_ID@ embedded, inserted after @INVOICE_ID@
    # was already processed in a single-pass dict-order iteration).
    for _ in range(20):
        old = raw
        for key, value in ctx.items():
            if value is None:
                continue
            raw = raw.replace(f"@{key}@", str(value))
        if raw == old:
            break
    return raw


def draft_list_html(draft_text: str) -> str:
    lines = [line for line in draft_text.split("\n") if line.strip()]
    items = "".join(f"<li>{line}</li>" for line in lines)
    return f'<ol class="draft-list">{items}</ol>'


def audit_list_html(audit: list[dict]) -> str:
    if not audit:
        return '<p class="muted">No decision recorded yet &mdash; approval is pending.</p>'
    rows = "".join(
        f'<li><strong>{entry["to"]}</strong>'
        f'<span class="muted"> by {entry["by"]} &mdash; {entry["detail"]}</span></li>'
        for entry in audit
    )
    return f'<ul class="audit-list">{rows}</ul>'


# --------------------------------------------------------------------------- #
# HTTP handler
# --------------------------------------------------------------------------- #
class Handler(BaseHTTPRequestHandler):
    session: AppraisalSession = None  # set by Server.launch

    # -- helpers ------------------------------------------------------------ #
    def _send(self, status: int, body: bytes, content_type: str = "text/html; charset=utf-8") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_form(self) -> dict[str, str]:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else ""
        out: dict[str, str] = {}
        for pair in raw.split("&"):
            if "=" in pair:
                key, _, value = pair.partition("=")
                out[key] = value.replace("+", " ")
        return out

    def _redirect(self, location: str, status: int = 302) -> None:
        self.send_response(status)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # -- routing ------------------------------------------------------------ #
    def do_GET(self) -> None:  # noqa: N802 (matches http.server)
        path = urlparse(self.path).path
        if path.startswith("/approval/"):
            self.handle_approval_get(path.split("/", 2)[2])
        elif path == "/static/style.css":
            self.serve_static("style.css")
        elif path in ("/", "/index.html"):
            self._redirect(f"/approval/{self.session.invoice.id}")
        else:
            self._send(404, b"<html><body><h1>404 not found</h1></body></html>")

    def do_POST(self) -> None:  # noqa: N802 (matches http.server)
        path = urlparse(self.path).path
        if path.startswith("/approval/"):
            self.handle_approval_post(path.split("/", 2)[2])
        else:
            self._send(404, b"<html><body><h1>404 not found</h1></body></html>")

    # -- approval GET ----------------------------------------------------- #
    def handle_approval_get(self, invoice_id: str) -> None:
        invoice = self.session.invoice
        if invoice.id != invoice_id:
            self._send(
                404,
                f"<html><body><h1>404: unknown invoice {invoice_id!r}</h1></body></html>".encode(),
            )
            return

        # The session drives the lifecycle at startup; the screen only reads the
        # engine state (PENDING_APPROVAL by default), then the approve/reject
        # step moves it to APPROVED or REJECTED and persists the receipt.
        decision_record = self.session.store.get(invoice.id)
        saved = (
            decision_record
            if decision_record and decision_record.get("status") in (Status.APPROVED, Status.REJECTED)
            else None
        )

        ctx = {
            "APP_TITLE": "CashFlowEngine — Approval screen",
            "INVOICE_ID": invoice.id,
            "SUPPLIER": invoice.supplier,
            "CLIENT": invoice.client,
            "CURRENCY": invoice.currency,
            "AMOUNT": f'{invoice.base_amount:,.2f} {invoice.currency}',
            "DUE_DATE": invoice.due_date.isoformat(),
            "DAYS_OVERDUE": str(invoice.days_overdue),
            "DISCOUNT_RATE": f'{invoice.discount_rate:.1f}%',
            "DISCOUNT_AMOUNT": f'{invoice.discount_amount:,.2f} {invoice.currency}',
            "NET_AMOUNT": f'{invoice.net_amount:,.2f} {invoice.currency}',
            "DRAFT": draft_list_html(invoice.draft_text),
            "STATUS": invoice.status,
            "DECISION": saved["decision"].title() if saved else "Pending",
            "DECISION_BY": saved["approved_by"] if saved else "—",
            "DECISION_AT": saved["at"] if saved else "—",
            "DECISION_BODY": (
                DECISION_FORM_HTML.replace("@BY@", "manager-1")
                if not saved
                else (
                    f'<p class="saved-note">Decision saved: <span class="badge badge--{invoice.status}">'
                    f"{invoice.status}</span> by <strong>{saved['approved_by']}</strong> at "
                    f"{saved['at']}. The invoice now sits at {invoice.status}.</p>"
                )
            ),
            "AUDIT": audit_list_html(saved["audit"] if saved else []),
            "SAVED": saved is not None,
        }
        body = render_template("approval.html", **ctx).encode("utf-8")
        self._send(200, body)

    # -- approval POST ---------------------------------------------------- #
    def handle_approval_post(self, invoice_id: str) -> None:
        form = self._read_form()
        decision = form.get("decision", "").lower()
        by = form.get("by", "manager-1")
        if decision not in ALLOWED_DECISIONS:
            self._send(
                400,
                f'<html><body><h1>400 bad decision: {decision!r}</h1>'
                f'<p>Expected <code>approve</code> or <code>reject</code>.</p>'
                f'</body></html>'.encode("utf-8"),
            )
            return

        with self._lock:
            if self._decided:
                self._send(
                    409,
                    '<html><body><h1>409 double submit</h1>'
                    '<p>A decision has already been saved for this invoice.</p>'
                    '</body></html>',
                )
                return
            self._decided = True

        try:
            record = self.session.decide(decision, by)
        except (PaymentGuardError, ValueError, InvariantError) as exc:
            self._send(
                409,
                f'<html><body><h1>409 guarded: {exc}</h1>'
                f'</body></html>'.encode("utf-8"),
            )
            return

        # Re-render with the saved decision shown back to the manager.
        self.handle_approval_get(invoice_id)

    # -- static ------------------------------------------------------------ #
    def serve_static(self, filename: str) -> None:
        path = (STATIC_DIR / filename).resolve()
        if not path.is_file() or not str(path).startswith(str(STATIC_DIR.resolve())):
            self._send(404, b"not found")
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/css; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:  # quieter console
        print(f"[approval] {fmt % args}", flush=True)


# --------------------------------------------------------------------------- #
# server
# --------------------------------------------------------------------------- #
class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, runner: Handler, addr: str, port: int) -> None:
        super().__init__((addr, port), runner)
        Handler.session = runner.session


def main() -> None:
    parser = argparse.ArgumentParser(description="CashFlowEngine approval screen (stdlib-only)")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"bind port (default {DEFAULT_PORT})")
    args = parser.parse_args()

    session = AppraisalSession(REPO_ROOT / "data" / "approvals.json")
    # Attach the live session to the request handler class (shared across
    # request threads, one sample invoice per server instance).
    Handler.session = session
    server = Server(Handler, args.host, args.port)
    print(f"\nCashFlowEngine approval screen -> http://{args.host}:{args.port}/approval/{session.invoice.id}\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped", flush=True)
        raise SystemExit(0)


if __name__ == "__main__":
    main()
