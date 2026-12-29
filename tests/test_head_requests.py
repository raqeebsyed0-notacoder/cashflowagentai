"""HEAD must mirror GET headers, never 501.

Health checkers, uptime probes and link unfurlers send HEAD. Without
do_HEAD, BaseHTTPRequestHandler answers 501 Unsupported method, which
reads as a dead site on test day even while GET works.
"""

from __future__ import annotations

import http.client
import threading
from pathlib import Path

import pytest

import cashflow.web.app as web


@pytest.fixture()
def port(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, healthy_storage):
    monkeypatch.setattr(web, "CASHFLOW_DIRECTOR_TOKEN", "head-probe-token")
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(healthy_storage["db"]))
    session = web.AppraisalSession(tmp_path / "approvals.json")
    monkeypatch.setattr(web.Handler, "session", session)
    server = web.Server(web.Handler, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _request(port: int, method: str, path: str):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path)
        raw = conn.getresponse()
        body = raw.read()
        headers = {k.lower(): v for k, v in raw.getheaders()}
        return raw.status, headers, body
    finally:
        conn.close()


@pytest.mark.parametrize(
    "path",
    ["/health", "/login", "/static/qafloor-selected-logo-05.png"],
)
def test_head_mirrors_get_without_body(port: int, path: str) -> None:
    get_status, get_headers, get_body = _request(port, "GET", path)
    head_status, head_headers, head_body = _request(port, "HEAD", path)
    assert get_status == 200
    assert head_status == 200, f"HEAD {path} must not 501"
    assert head_body == b""
    assert head_headers["content-length"] == str(len(get_body))
    assert head_headers["content-type"] == get_headers["content-type"]


def test_head_unknown_path_is_404_not_501(port: int) -> None:
    status, _, body = _request(port, "HEAD", "/no-such-page")
    assert status == 404
    assert body == b""
