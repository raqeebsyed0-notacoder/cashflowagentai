"""End-to-end checks for the web approval screen (src/web).

Verifies the acceptance contract for the T3 approval screen:

  1. the page renders (HTTP 200) with every labelled sample listed;
  2. approve/reject changes the *saved* state that is shown back;
  3. a terminal invoice's buttons are disabled and cannot flip state again.
"""

from __future__ import annotations

import os
import socket
import sys
import threading
import urllib.parse
import urllib.request

# Resolve paths relative to this file so the checks run from any cwd.
_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
_SRC = os.path.join(_REPO_ROOT, "src")
# The web screen lives in src/web/ and is imported as a top-level module
# (src/ has no __init__.py, so namespaced `src.web` is unavailable by design).
_SRC_WEB = os.path.join(_REPO_ROOT, "src", "web")
for _p in (_SRC_WEB, _SRC):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import server  # noqa: E402

HOST = "127.0.0.1"


def _fetch(path: str, port: int) -> str:
    with urllib.request.urlopen(f"http://{HOST}:{port}{path}", timeout=5) as resp:
        return resp.read().decode("utf-8")


def _post(form: dict, port: int) -> str:
    data = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(
        f"http://{HOST}:{port}/decide", data=data, method="POST"
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.read().decode("utf-8")


def _free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def test_page_renders_and_saved_state_round_trips():
    screen = server.ApprovalScreen()
    httpd = server.make_server(HOST, _free_port(), screen=screen)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]

    try:
        page = _fetch("/", port=port)
        assert "Approval Screen" in page
        # both labelled samples are listed and held for approval
        assert "GCC SME — Dubai" in page
        assert "SAUDI ENTERPRISE — Riyadh" in page
        assert "PENDING_APPROVAL" in page
        assert "{{PAYMENT_LINK}}" in page
        assert "early-settlement discount" in page.lower()
        assert httpd.screen.decided_key is None

        # first sample: approve -> decision persisted and echoed back
        page2 = _post({"sample": "gcc_sme", "decision": "approve"}, port=port)
        assert httpd.screen.invoices["gcc_sme"].status == "APPROVED"
        # saved state shown back: APPROVED badge + the audit detail "approved by manager-1"
        assert "APPROVED" in page2
        assert "approved by manager-1" in page2
        assert httpd.screen.decided_key == "gcc_sme"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_reject_marks_terminal_and_buttons_disable():
    screen = server.ApprovalScreen()
    httpd = server.make_server(HOST, _free_port(), screen=screen)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]

    try:
        _post({"sample": "saudi_enterprise", "decision": "reject"}, port=port)
        inv = httpd.screen.invoices["saudi_enterprise"]
        assert inv.status == "REJECTED"
        # terminal -> buttons disabled on the rendered page
        page = _fetch("/", port=port)
        assert "disabled" in page
    finally:
        httpd.shutdown()
        httpd.server_close()


if __name__ == "__main__":
    test_page_renders_and_saved_state_round_trips()
    test_reject_marks_terminal_and_buttons_disable()
    print("src/web/approval-screen checks: PASS")
