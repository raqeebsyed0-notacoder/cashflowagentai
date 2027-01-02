"""L10-R2: statement coverage of the approval web surface (src/cashflow/web/app.py).

This module pins the app.py coverage floor by exercising the parts of the
surface the other web suites do not reach: the redirect and 404 routes, the
static stylesheet route and the static path guard, the corrupt-receipt and
failed-write paths of the receipt store, the idempotent base-state guard, the
template engine's None-value skip, the loopback bind check, and the main()
entry point.

The routing tests speak HTTP to a real server on an ephemeral loopback port
(the same harness shape as the lifecycle suite). The store, template, bind
check and main() tests drive those units directly. Nothing here writes into
the working tree: receipts go to tmp_path and the audit file comes from the
suite-wide CASHFLOW_AUDIT_FILE fixture in conftest.py.
"""

from __future__ import annotations

import http.client
import sys
import threading
from pathlib import Path
from urllib.parse import urlencode

import pytest

import cashflow.web.app as web


# --------------------------------------------------------------------------- #
# a real server on an ephemeral loopback port
# --------------------------------------------------------------------------- #
class Server:
    """The real approval server, serving on a real ephemeral loopback port."""

    def __init__(self, receipt: Path) -> None:
        self.session = web.AppraisalSession(receipt)
        web.Handler.session = self.session
        self.httpd = web.Server(web.Handler, "127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self) -> "Server":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self._thread.join(timeout=10)

    def _send(
        self, method: str, path: str, body: bytes | None = None, headers: dict | None = None
    ) -> tuple[int, dict, str]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            text = response.read().decode("utf-8", errors="replace")
            return (
                response.status,
                {key.lower(): value for key, value in response.getheaders()},
                text,
            )
        finally:
            connection.close()

    def get(self, path: str) -> tuple[int, dict, str]:
        return self._send("GET", path)

    def post(self, path: str, fields: dict) -> tuple[int, dict, str]:
        return self._send(
            "POST",
            path,
            urlencode(fields).encode("ascii"),
            {"Content-Type": "application/x-www-form-urlencoded"},
        )


# --------------------------------------------------------------------------- #
# routing: redirect, static, 404
# --------------------------------------------------------------------------- #
def test_root_serves_the_landing_page(tmp_path: Path) -> None:
    receipt = tmp_path / "approvals.json"
    with Server(receipt) as live:
        for path in ("/", "/index.html"):
            status, headers, body = live.get(path)
            assert status == 200, f"{path} did not serve the landing page: {status}"
            assert "QA FLOOR" in body, f"{path} has no Qafloor hero"
            assert "Open the demo" in body, f"{path} has no primary CTA"
            assert 'href="/signup"' in body, f"{path} has no sign up link"
            assert "Director session cookie required" not in body
        # Anonymous: the dashboard hands off to sign in, not to a bare 401.
        # A signed-in visitor is redirected to /room (FP-06 tests).
        for path in ("/dashboard", "/dashboard/", "/dashboard/index.html"):
            status, headers, _ = live.get(path)
            assert status == 302, f"{path} did not redirect: {status}"
            assert headers.get("location") == "/login"


def test_dashboard_assets_are_served_under_static(tmp_path: Path) -> None:
    receipt = tmp_path / "approvals.json"
    with Server(receipt) as live:
        css_status, css_headers, css_body = live.get("/static/qafloor-dashboard/fonts.css")
        assert css_status == 200 and css_headers.get("content-type", "").startswith("text/css")
        assert "@font-face" in css_body
        js_status, js_headers, js_body = live.get("/static/qafloor-dashboard/app.js")
        assert js_status == 200 and js_headers.get("content-type", "").startswith("text/javascript")
        assert "/chat" in js_body
        escape_status, _escape_headers, _escape_body = live.get("/static/../app.py")
        assert escape_status == 404


def test_static_route_serves_the_stylesheet(tmp_path: Path) -> None:
    receipt = tmp_path / "approvals.json"
    with Server(receipt) as live:
        status, headers, body = live.get("/static/style.css")
    assert status == 200, f"the stylesheet route did not serve the file: {status}"
    assert headers.get("content-type", "").startswith("text/css"), headers.get("content-type")
    assert body.strip(), "the stylesheet response was empty"


def test_dashboard_assets_are_in_the_repo() -> None:
    dash = web.DASHBOARD_DIR
    assert (dash / "index.html").is_file()
    assert (dash / "fonts.css").is_file()
    assert (dash / "app.js").is_file()
    assert (dash / "assets" / "qafloor-bg.mp4").is_file()
    assert web.STATIC_CONTENT_TYPES[".mp4"] == "video/mp4"


def test_unknown_routes_return_404(tmp_path: Path) -> None:
    receipt = tmp_path / "approvals.json"
    with Server(receipt) as live:
        get_status, _get_headers, get_body = live.get("/no-such-page")
        post_status, _post_headers, _post_body = live.post("/no-such-page", {"decision": "approve"})
    assert get_status == 404 and "404" in get_body
    assert post_status == 404


# --------------------------------------------------------------------------- #
# static path guard (not reachable through the router, so driven directly)
# --------------------------------------------------------------------------- #
class _RecordingHandler:
    """Stand-in for Handler that only records what _send was called with."""

    def __init__(self) -> None:
        self.sent: list[tuple[int, object, object]] = []

    def _send(self, status: int, body: object, content_type: object = None) -> None:
        self.sent.append((status, body, content_type))


def test_static_guard_refuses_a_path_outside_the_static_root() -> None:
    handler = _RecordingHandler()
    web.Handler.serve_static(handler, "..")  # type: ignore[arg-type]
    assert handler.sent[-1][0] == 404


def test_static_guard_serves_a_real_file() -> None:
    handler = _RecordingHandler()
    web.Handler.serve_static(handler, "style.css")  # type: ignore[arg-type]
    status, body, content_type = handler.sent[-1]
    assert status == 200
    assert content_type == "text/css; charset=utf-8"
    assert body


# --------------------------------------------------------------------------- #
# receipt store: corrupt read and failed write
# --------------------------------------------------------------------------- #
def test_receipt_store_tolerates_a_corrupt_file(tmp_path: Path) -> None:
    receipt = tmp_path / "approvals.json"
    receipt.write_text("{not valid json", encoding="utf-8")
    store = web.ApprovalStore(receipt)
    assert store.get("INV-1") is None


def test_receipt_store_cleans_up_when_the_write_fails(tmp_path: Path) -> None:
    # The atomic replace cannot land on a directory, so save() refuses and
    # must remove its own temporary file before re-raising.
    target = tmp_path / "approvals.json"
    target.mkdir()
    store = web.ApprovalStore(target)
    with pytest.raises(OSError):
        store.save("INV-1", {"decision": "approve"})
    assert list(tmp_path.glob(".approvals-*.tmp")) == []


# --------------------------------------------------------------------------- #
# session base-state guard and the template engine
# --------------------------------------------------------------------------- #
def test_base_state_guard_is_idempotent(tmp_path: Path) -> None:
    session = web.AppraisalSession(tmp_path / "approvals.json")
    assert session.invoice.status == "PENDING_APPROVAL"
    session._ensure_base_state()  # the invoice is already ingested: early return
    assert session.invoice.status == "PENDING_APPROVAL"
    assert session.invoice.id in session.engine.invoices


def test_render_template_skips_none_values() -> None:
    rendered = web.render_template("approval.html", INVOICE_ID="INV-XYZ", MISSING=None)
    assert "INV-XYZ" in rendered


# --------------------------------------------------------------------------- #
# loopback bind check
# --------------------------------------------------------------------------- #
def test_loopback_bind_is_allowed() -> None:
    web._check_origin_bind_address("127.0.0.1")  # no raise


def test_non_loopback_bind_is_refused_without_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CASHFLOW_ALLOW_NON_LOCAL", raising=False)
    with pytest.raises(ValueError):
        web._check_origin_bind_address("0.0.0.0")


def test_non_loopback_bind_is_allowed_with_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CASHFLOW_ALLOW_NON_LOCAL", "1")
    web._check_origin_bind_address("0.0.0.0")  # no raise


# --------------------------------------------------------------------------- #
# main() entry point
# --------------------------------------------------------------------------- #
def test_main_starts_and_stops_cleanly(monkeypatch: pytest.MonkeyPatch) -> None:
    started: dict[str, object] = {}
    # The server refuses to start without a pinned CSRF secret; this test is
    # about the start/stop path, so it supplies one.
    monkeypatch.setenv("CASHFLOW_CSRF_SECRET", "s" * 32)

    class FakeServer:
        def __init__(self, runner: type, addr: str, port: int) -> None:
            started["addr"] = addr
            started["port"] = port
            self.session = runner.session

        def serve_forever(self) -> None:
            raise KeyboardInterrupt

    monkeypatch.setattr(web, "Server", FakeServer)
    monkeypatch.setattr(sys, "argv", ["app.py", "--host", "127.0.0.1", "--port", "0"])
    with pytest.raises(SystemExit) as exitinfo:
        web.main()
    assert exitinfo.value.code == 0
    assert started["addr"] == "127.0.0.1"
