"""The dashboard CSV import route: auth, labels, currency, precision, VAT.

The route is a preview: it runs the existing importer and returns JSON. It
writes no ledger. Tests use a real tenant session and the page's CSRF token,
so the guards exercised here are the ones a browser hits.
"""
from __future__ import annotations

import http.client
import json
import re
import threading
from urllib.parse import urlencode

import pytest

from cashflow.tenancy import TenantStore
from cashflow.web import app as web_app

CSV_OK = (
    "date,description,amount,currency,type,vat\n"
    "2026-01-05,Invoice,100.000,AED,in,15.000\n"
    "2026-01-06,Rent,50.00,AED,out,0.000\n"
    "2026-01-07,Blank vat,5.00,AED,in,\n"
)

CSV_MIXED = (
    "date,description,amount,currency,type\n"
    "2026-01-05,AED row,10.00,AED,in\n"
    "2026-01-06,USD row,7.50,USD,in\n"
)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    db = tmp_path / "tenants.db"
    monkeypatch.setenv("QAFLOOR_TENANT_DB", str(db))
    monkeypatch.setenv("QAFLOOR_OUTBOX_FILE", str(tmp_path / "outbox.jsonl"))
    web_app.Handler.session = web_app.AppraisalSession(tmp_path / "approvals.json")
    web_app.Handler._tenant_principal = None
    server = web_app.Server(web_app.Handler, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    store = TenantStore(db)
    tenant = store.create_tenant("Aurora Trading", ttl_days=30)
    viewer = store.invite_user(tenant["id"], "viewer@example.com", "viewer")
    director = store.invite_user(tenant["id"], "director@example.com", "director")
    store.close()
    web_app._RATE_HITS.clear()
    web_app._LOGIN_FAILS.clear()
    yield server.server_address[1], {
        "tenant_id": tenant["id"],
        "viewer": {"email": "viewer@example.com", "token": viewer["token"]},
        "director": {"email": "director@example.com", "token": director["token"]},
    }
    server.shutdown()
    server.server_close()


def call(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    h = dict(headers or {})
    data = None
    if body is not None:
        if isinstance(body, tuple):
            content_type, data = body
            h["Content-Type"] = content_type
        else:
            data = json.dumps(body)
            h["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=h)
    response = conn.getresponse()
    text = response.read().decode("utf-8", errors="replace")
    hdrs = {key.lower(): value for key, value in response.getheaders()}
    conn.close()
    return response.status, text, hdrs


def accept(port, email, token):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    conn.request(
        "POST",
        "/invite/accept",
        body=urlencode({"email": email, "token": token}),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    response = conn.getresponse()
    response.read()
    cookies = [value.split(";")[0] for key, value in response.getheaders()
               if key.lower() == "set-cookie"]
    conn.close()
    assert response.status == 302, response.status
    return "; ".join(cookies)


def multipart(fields, filename, content):
    boundary = "----qafloorBoundary7MA"
    chunks = []
    for name, value in fields.items():
        chunks.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )
    chunks.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: text/csv\r\n\r\n".encode("utf-8")
    )
    chunks.append(content.encode("utf-8"))
    chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return f"multipart/form-data; boundary={boundary}", b"".join(chunks)


def page_csrf(port, cookie):
    status, page, _ = call(port, "GET", "/room", headers={"Cookie": cookie})
    assert status == 200, page[:400]
    match = re.search(r'<meta name="csrf-token" content="([A-Za-z0-9_-]{20,})"', page)
    assert match, "dashboard page has no CSRF meta"
    return match.group(1)


def upload(port, cookie, fields, content, filename="movements.csv"):
    headers = {"Cookie": cookie}
    content_type, body = multipart(fields, filename, content)
    return call(port, "POST", "/import", (content_type, body), headers=headers)


def test_get_import_is_405(env):
    port, _ = env
    status, _, headers = call(port, "GET", "/import")
    assert status == 405
    assert headers.get("allow") == "POST"


def test_import_requires_sign_in(env):
    port, _ = env
    content_type, body = multipart({"data_label": "sample"}, "a.csv", CSV_OK)
    status, raw, _ = call(port, "POST", "/import", (content_type, body))
    assert status == 401
    assert json.loads(raw)["ok"] is False


def test_import_requires_data_label(env):
    port, t = env
    cookie = accept(port, t["viewer"]["email"], t["viewer"]["token"])
    csrf = page_csrf(port, cookie)
    status, raw, _ = upload(port, cookie, {"csrf_token": csrf}, CSV_OK)
    assert status == 400
    assert "data_label" in json.loads(raw)["reason"]


def test_import_sample_returns_exact_totals_vat_and_strings(env):
    port, t = env
    cookie = accept(port, t["viewer"]["email"], t["viewer"]["token"])
    csrf = page_csrf(port, cookie)
    status, raw, _ = upload(
        port, cookie, {"csrf_token": csrf, "data_label": "sample"}, CSV_OK
    )
    assert status == 200, raw[:400]
    data = json.loads(raw)
    assert data["ok"] is True
    assert data["data_label"] == "sample"
    assert data["row_count"] == 3
    # Decimal strings, never floats: three decimals survive the JSON hop.
    assert data["rows"][0]["amount"] == "100.000"
    assert data["rows"][0]["vat"] == "15.000"
    assert data["totals_in"] == {"AED": "105.000"}
    assert data["totals_out"] == {"AED": "50.00"}
    assert data["totals_vat_in"] == {"AED": "15.000"}
    assert data["totals_vat_out"] == {"AED": "0.000"}
    assert data["net"] == {"AED": "55.000"}


def test_import_row_errors_keep_valid_rows_and_totals(env):
    port, t = env
    cookie = accept(port, t["viewer"]["email"], t["viewer"]["token"])
    csrf = page_csrf(port, cookie)
    content_type, body = multipart(
        {"csrf_token": csrf, "data_label": "sample"},
        "partial.csv",
        "date,description,amount,currency,type\n"
        "2026-01-05,Good row,100.000,AED,in\n"
        "2026-01-06,Bad row,-5.00,AED,in\n",
    )
    status, raw, _ = call(port, "POST", "/import", (content_type, body), headers={"Cookie": cookie})
    assert status == 200, raw[:400]
    data = json.loads(raw)
    assert data["ok"] is False
    # The valid row is still totalled so the operator can see what is wrong.
    assert data["totals_in"] == {"AED": "100.000"}
    assert data["net"] == {"AED": "100.000"}
    assert any(e["field"] == "amount" for e in data["errors"])


def test_import_mixed_currency_is_refused_not_summed(env):
    port, t = env
    cookie = accept(port, t["viewer"]["email"], t["viewer"]["token"])
    csrf = page_csrf(port, cookie)
    status, raw, _ = upload(
        port, cookie, {"csrf_token": csrf, "data_label": "sample"}, CSV_MIXED
    )
    assert status == 200
    data = json.loads(raw)
    assert data["ok"] is False
    assert data["row_count"] == 0
    assert data["totals_in"] == {} and data["totals_out"] == {}
    assert data["net"] == {}
    error = data["errors"][0]
    assert error["field"] == "currency" and error["row_number"] == 0
    assert "AED" in error["message"] and "USD" in error["message"]
    assert "stated rate" in error["message"]


def test_import_real_requires_confirmation(env):
    port, t = env
    cookie = accept(port, t["director"]["email"], t["director"]["token"])
    csrf = page_csrf(port, cookie)
    status, raw, _ = upload(
        port, cookie, {"csrf_token": csrf, "data_label": "real"}, CSV_OK
    )
    assert status == 400
    assert "confirmation" in json.loads(raw)["reason"]


def test_import_real_requires_director_role(env):
    port, t = env
    cookie = accept(port, t["viewer"]["email"], t["viewer"]["token"])
    csrf = page_csrf(port, cookie)
    status, raw, _ = upload(
        port,
        cookie,
        {"csrf_token": csrf, "data_label": "real", "real_confirm": "yes"},
        CSV_OK,
    )
    assert status == 403
    assert "director or owner" in json.loads(raw)["reason"]


def test_import_real_accepted_for_director_with_confirmation(env):
    port, t = env
    cookie = accept(port, t["director"]["email"], t["director"]["token"])
    csrf = page_csrf(port, cookie)
    status, raw, _ = upload(
        port,
        cookie,
        {"csrf_token": csrf, "data_label": "real", "real_confirm": "yes"},
        CSV_OK,
    )
    assert status == 200, raw[:400]
    data = json.loads(raw)
    assert data["ok"] is True
    assert data["data_label"] == "real"
    assert data["row_count"] == 3


def test_import_rejects_stale_csrf(env):
    port, t = env
    cookie = accept(port, t["viewer"]["email"], t["viewer"]["token"])
    status, raw, _ = upload(
        port, cookie, {"csrf_token": "bad-token-value", "data_label": "sample"}, CSV_OK
    )
    assert status == 403
    assert "stale" in json.loads(raw)["reason"]


def test_import_json_fallback_works(env):
    port, t = env
    cookie = accept(port, t["viewer"]["email"], t["viewer"]["token"])
    csrf = page_csrf(port, cookie)
    status, raw, _ = call(
        port,
        "POST",
        "/import",
        {"csv": CSV_OK, "data_label": "sample", "csrf_token": csrf},
        headers={"Cookie": cookie},
    )
    assert status == 200, raw[:400]
    data = json.loads(raw)
    assert data["ok"] is True
    assert data["totals_in"] == {"AED": "105.000"}


def test_dashboard_hides_real_for_a_viewer(env):
    port, t = env
    cookie = accept(port, t["viewer"]["email"], t["viewer"]["token"])
    status, page, _ = call(port, "GET", "/room", headers={"Cookie": cookie})
    assert status == 200
    assert 'id="import-open"' in page
    assert 'id="import-panel"' in page
    # The viewer sees the sample option only, and no confirmation row.
    assert re.search(r'value="real"\s+disabled', page)
    assert re.search(r'id="import-confirm-row"\s+hidden', page)
    assert "director or owner" in page


def test_dashboard_offers_real_and_confirmation_to_a_director(env):
    port, t = env
    cookie = accept(port, t["director"]["email"], t["director"]["token"])
    status, page, _ = call(port, "GET", "/room", headers={"Cookie": cookie})
    assert status == 200
    assert re.search(r'value="real"(?!\s+disabled)', page)
    assert 'id="import-confirm-row"' in page
    assert not re.search(r'id="import-confirm-row"\s+hidden', page)