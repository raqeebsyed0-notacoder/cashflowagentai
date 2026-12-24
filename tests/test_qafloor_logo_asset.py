"""Selected Qafloor logo survives text-only GitHub snapshot deploys.

Northflank builds from GitHub, and the snapshot push cannot carry binary
files, so the PNG was missing there. The exact selected-logo bytes ship as
base64 text and the runtime serves/writes them unchanged.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import shutil
import threading
from pathlib import Path

from cashflow.web import app as web_app

SELECTED_LOGO_MD5 = "1c147441350e2c10ee4739fc84e19914"
STATIC = Path(web_app.__file__).resolve().parent / "static"


def test_embedded_logo_decodes_to_selected_bytes():
    encoded = (STATIC / "qafloor-selected-logo-05.png.b64").read_text(
        encoding="ascii")
    logo = base64.b64decode(encoded)
    assert hashlib.md5(logo).hexdigest() == SELECTED_LOGO_MD5
    original = STATIC / "qafloor-selected-logo-05.png"
    if original.is_file():
        assert logo == original.read_bytes()


def test_runtime_serves_and_writes_logo_when_png_missing(tmp_path, monkeypatch):
    # Simulate the Northflank checkout: base64 text present, PNG binary absent.
    shutil.copy(STATIC / "qafloor-selected-logo-05.png.b64", tmp_path)
    monkeypatch.setattr(web_app, "STATIC_DIR", tmp_path)
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "a.json")
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        conn = http.client.HTTPConnection(
            "127.0.0.1", server.server_address[1], timeout=10)
        conn.request("GET", "/static/qafloor-selected-logo-05.png")
        resp = conn.getresponse()
        body = resp.read()
        assert resp.status == 200
        assert resp.getheader("Content-Type") == "image/png"
        assert hashlib.md5(body).hexdigest() == SELECTED_LOGO_MD5
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
    written = tmp_path / "qafloor-selected-logo-05.png"
    assert written.is_file()
    assert hashlib.md5(written.read_bytes()).hexdigest() == SELECTED_LOGO_MD5
