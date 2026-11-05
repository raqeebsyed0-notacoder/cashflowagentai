"""Approval screen — web UI for the CashFlowEngine sample-data demo.

Human-in-the-loop approval gate (blueprint Task 6 / EUP-503). The engine is
the in-memory ``CashFlowEngine`` from ``src/cashflow``: it runs entirely
in-process (stdlib only, no database, no network).

Built-ins
---------
GET  /             Approval screen: every labelled sample invoice, in its
                   current engine state, with the Gulf-Arabic draft and the
                   dynamic-discount breakdown and Approve/Reject buttons.
POST /decide       ``sample`` (sample key) + ``decision`` (approve|reject).
                   Applies the decision to the engine, persists it, then
                   re-renders the same screen with the *saved* state shown
                   back for that invoice.

Usage
-----
    cd <repo>
    python3 -m src.web.server        # or: python3 src/web/server.py

Then open http://127.0.0.1:8000/.
"""

from __future__ import annotations

import html
import json
import os
import pathlib
import sys
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

# Make `import cashflow` resolve when the module is executed as a script
# (e.g. `python3 -m src.web.server`), without a package install.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from cashflow import CashFlowEngine  # noqa: E402
from cashflow.models import Invoice, Status  # noqa: E402
from cashflow.sample import sample_invoice  # noqa: E402

SAMPLE_DIR = pathlib.Path(__file__).resolve().parent.parent / "demo" / "samples"
TODAY = date.today()
HOST = os.environ.get("APPROVAL_HOST", "127.0.0.1")
PORT = int(os.environ.get("APPROVAL_PORT", "8000"))
SUGGESTED_BASE = f"http://{HOST}:{PORT}"


# --------------------------------------------------------------------------
# Sample data
# --------------------------------------------------------------------------

def _load_samples(samples_dir: pathlib.Path) -> list[dict]:
    """Read every labelled *.json in the given samples directory."""
    samples = []
    for f in sorted(samples_dir.glob("*.json")):
        payload = json.loads(f.read_text(encoding="utf-8"))
        samples.append({
            "key": f.stem,                        # gcc_sme / saudi_enterprise
            "label": payload.get("label", f.stem),
            "client_name": payload.get("client_name", "Client"),
            "amount": float(payload.get("amount", 0)),
            "currency": payload.get("currency", "SAR"),
            "invoice_number": payload.get("invoice_number", "N/A"),
            "erp_invoice_id": payload.get("erp_invoice_id", "N/A"),
            "due_date": payload.get("due_date", ""),
        })
    return samples


# --------------------------------------------------------------------------
# Engine setup (ingest -> risk -> draft -> HOLD)
# --------------------------------------------------------------------------

def _build_engine_and_invoices(samples: list[dict]):
    """Run each sample through the engine up to PENDING_APPROVAL."""
    engine = CashFlowEngine()
    invoices = {}
    for i, sample in enumerate(samples, 1):
        inv = Invoice(
            id=f"CMPD-DEMO-{i:03d}",
            supplier="Sample Supplier",
            client=sample["client_name"],
            currency=sample["currency"],
            base_amount=__import__("decimal").Decimal(str(sample["amount"])),
            due_date=date.fromisoformat(sample["due_date"]),
        )
        engine.ingest(inv)
        engine.risk_score(inv, today=TODAY)
        engine.draft(inv, today=TODAY)
        engine.hold(inv)
        invoices[sample["key"]] = inv
    return engine, invoices


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

def _esc(value) -> str:
    return html.escape(str(value), quote=False)


def _amount(value, currency) -> str:
    return f"{value:,.2f} {currency}"


def _status_badge(status: str) -> str:
    palette = {
        "PENDING_APPROVAL": "#b45309",
        "APPROVED": "#15803d",
        "REJECTED": "#b91c1c",
        "RECONCILED": "#1d4ed8",
        "DISPATCHED": "#6b7280",
        "PARTIALLY_PAID": "#ca8a04",
        "CANCELLED": "#6b7280",
    }
    color = palette.get(status, "#374151")
    return f'<span class="badge" style="background:{color}">{_esc(status)}</span>'


def _save_entry(engine, invoice) -> dict | None:
    for entry in reversed(engine.audit):
        if entry["invoice"] == invoice.id:
            return entry
    return None


def _render_page(screen, decided_key: str | None = None) -> str:
    rows = []
    for sample in screen.samples:
        inv = screen.invoices[sample["key"]]
        entry = _save_entry(screen.engine, inv)
        decided = (sample["key"] == decided_key)

        rows.append(
            "<article class=\"card\">"
            f"<header class=\"card-head\">"
            f"<span class=\"label\">{_esc(sample['label'])}</span>"
            f"<time>{_esc(sample['invoice_number'])} · {_esc(sample['erp_invoice_id'])}</time>"
            f"</header>"

            f"<p class=\"meta\">"
            f"<span>Client: {_esc(sample['client_name'])}</span>"
            f"<span>Amount: {_amount(inv.base_amount, inv.currency)}</span>"
            f"<span>Due: {inv.due_date.isoformat()} ({inv.days_overdue} days overdue)</span>"
            f"</p>"

            f"<p class=\"status-line\">Status: {_status_badge(inv.status)}"
            f"  <span class=\"saved\">{_esc(entry['detail']) if entry else ''}</span></p>"

            "<section class=\"panel\">"
            f"<h3>Gulf-Arabic draft</h3>"
            f"<pre class=\"draft\">{_esc(inv.draft_text)}</pre>"
            "</section>"

            "<section class=\"panel\">"
            f"<h3>Early-settlement discount</h3>"
            f"<p>Rate: <strong>{_amount(inv.discount_rate, 'pct')}%</strong></p>"
            f"<p>Off: <strong>{_amount(inv.discount_amount, inv.currency)}</strong></p>"
            f"<p>Net payable: <strong>{_amount(inv.net_amount, inv.currency)}</strong></p>"
            "</section>"

            f"<footer class=\"card-foot\">"
            f'<form method="post" action="/decide">'
            f'<input type="hidden" name="sample" value="{sample["key"]}">'
            f'<input type="hidden" name="decision" value="approve">'
            f'<button type="submit" class="btn approve" '
            f'{"disabled" if inv.is_terminal() else ""}>Approve →</button>'
            f'<input type="hidden" name="decision" value="reject">'
            f'<button type="submit" class="btn reject" '
            f'{"disabled" if inv.is_terminal() else ""}>Reject →</button>'
            f"</form>"
            f"</footer>"
            "</article>"
        )

    body = "\n".join(rows)

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CashFlowEngine — Approval Screen</title>
<style>
  :root {{
    color-scheme: light;
    --ink: #0f172a;
    --muted: #64748b;
    --line: #e2e8f0;
    --bg: #f8fafc;
    --card: #ffffff;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: "Segoe UI", "Noto Sans Arabic", system-ui, sans-serif;
    color: var(--ink);
    background: var(--bg);
    line-height: 1.5;
  }}
  header.site {{
    padding: 24px 20px 16px;
    border-bottom: 1px solid var(--line);
    background: var(--card);
  }}
  header.site h1 {{ font-size: 1.25rem; margin: 0 0 4px; }}
  header.site p {{ margin: 0; color: var(--muted); font-size: .9rem; }}
  main {{ padding: 16px 20px 40px; max-width: 960px; }}
  .card {{
    border: 1px solid var(--line);
    border-radius: 10px;
    padding: 16px 18px;
    margin: 14px 0;
    background: var(--card);
  }}
  .label {{
    display: inline-block;
    font-size: .72rem;
    font-weight: 700;
    letter-spacing: .08em;
    text-transform: uppercase;
    color: #fff;
    background: #374151;
    border-radius: 999px;
    padding: 2px 10px;
    margin-bottom: 6px;
  }}
  .card-head time {{ color: var(--muted); font-size: .82rem; }}
  .meta {{ color: var(--muted); font-size: .92rem; margin: 4px 0 8px; }}
  .meta span {{ display: block; margin-bottom: 3px; }}
  .status-line {{ margin: 8px 0 12px; font-size: .95rem; }}
  .badge {{
    color: #fff;
    border-radius: 999px;
    padding: 2px 12px;
    font-size: .82rem;
    font-weight: 700;
    white-space: nowrap;
  }}
  .saved {{ color: var(--muted); font-size: .82rem; }}
  .panel {{ border-top: 1px dashed var(--line); padding-top: 10px; margin-top: 10px; }}
  .panel h3 {{ font-size: .75rem; text-transform: uppercase; letter-spacing: .06em;
               color: var(--muted); margin: 0 0 6px; }}
  .draft {{
    background: #f1f5f9;
    border: 1px solid var(--line);
    border-radius: 6px;
    padding: 10px 12px;
    font-family: "Segoe UI", "Noto Sans Arabic", system-ui, sans-serif;
    font-size: .85rem;
    white-space: pre-wrap;
    word-break: break-word;
    margin: 0;
  }}
  .card-foot {{ margin-top: 12px; }}
  .btn {{
    font: inherit;
    border-radius: 8px;
    padding: 8px 14px;
    cursor: pointer;
    border: 1px solid transparent;
  }}
  .approve {{ background: #15803d; color: #fff; }}
  .reject {{ background: #b91c1c; color: #fff; margin-left: 8px; }}
  .approve:not(:disabled):hover {{ background: #166534; }}
  .reject:not(:disabled):hover {{ background: #991b1b; }}
  .btn:disabled {{ opacity: .45; cursor: not-allowed; }}
  footer.foot-note {{ color: var(--muted); font-size: .8rem; margin-top: 22px; }}
  .server-note {{
    margin-top: 18px;
    padding: 10px 14px;
    background: #fef3c7;
    border: 1px solid #fcd34d;
    border-radius: 8px;
    color: #92400e;
    font-size: .85rem;
  }}
</style>
</head>
<body>
  <header class="site">
    <h1>CashFlowEngine · Approval Screen</h1>
    <p>Human-in-the-loop gate for the labelled sample invoices.</p>
  </header>
  <main>
    {body}
    <footer class="foot-note">
      Saved state shown back per invoice after approve/reject (engine audit record).
    </footer>
  </main>
  <div class="server-note">
    Approval screen 127.0.0.1:{PORT} · {len(screen.samples)} sample invoice(s) held
    for approval. Decide each: <em>Approve</em> or <em>Reject</em>.
  </div>
</body>
</html>"""


# --------------------------------------------------------------------------
# HTTP surface
# --------------------------------------------------------------------------

class ApprovalScreen:
    """Held in memory for the life of the process."""

    def __init__(self, samples_dir: pathlib.Path | None = None) -> None:
        directory = samples_dir or SAMPLE_DIR
        self.samples = _load_samples(directory)
        self.engine, self.invoices = _build_engine_and_invoices(self.samples)
        self.decided_key: str | None = None

    def decide(self, sample_key: str, decision: str) -> str | None:
        """Record approve/reject for one invoice and return the audit detail."""
        inv = self.invoices[sample_key]
        by = "manager-1"
        if decision == "reject":
            self.engine.reject(inv, by=by)
        else:
            self.engine.approve(inv, by=by)
        self.decided_key = sample_key
        return _save_entry(self.engine, inv)


class _Handler(BaseHTTPRequestHandler):
    server_version = "CashFlowApproval/1.0"

    def _route(self):
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(length).decode("utf-8") if length else ""
        params = parse_qs(body)
        screen = self.server.screen

        if path == "/decide":
            sample_key = params.get("sample", [""])[0]
            decision = params.get("decision", [""])[0]
            if sample_key and decision in ("approve", "reject"):
                screen.decide(sample_key, decision)
            self._render(200)
        else:
            self._render(200)

    def _render(self, status: int) -> None:
        body = _render_page(self.server.screen, self.server.screen.decided_key)
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._route()

    def do_POST(self):
        self._route()

    def log_message(self, fmt, *args):  # keep the console quiet
        pass


def make_server(host: str = HOST, port: int = PORT, screen: ApprovalScreen | None = None):
    if screen is None:
        screen = ApprovalScreen()
    httpd = ThreadingHTTPServer((host, port), _Handler)
    httpd.screen = screen
    return httpd


def main() -> int:
    httpd = make_server()
    url = f"{SUGGESTED_BASE}/"
    print(f"Opening approval screen at {url}  ({len(httpd.screen.samples)} sample invoice(s))")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
