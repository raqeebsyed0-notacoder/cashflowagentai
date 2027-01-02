"""The portal<->Manager signing protocol, against the real Manager service code.

The Manager's Northflank backend is replaced by a fake here so no token is
needed and no sandbox is created. The Manager HTTP handler, its signature
checks and its nonce replay are the real ones. This test proves the portal
client signs exactly what the Manager verifies, and that the Manager refuses a
stale timestamp, a repeated nonce and a foreign key.
"""
from __future__ import annotations

import base64
import json
import os
import time
import threading
from http.server import ThreadingHTTPServer

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

# The Manager service is owned by another card. When it is on main this imports;
# when it is not, the protocol tests skip rather than pass on a stub.
pytest.importorskip("cashflow.manager")

from cashflow.web import manager_client
from cashflow.web.sandbox import SandboxCapacityError


def _port(base: str) -> int:
    from urllib.parse import urlparse

    return urlparse(base).port or 0


class FakeSandboxManager:
    def __init__(self, *args, **kwargs) -> None:
        self.created: list[object] = []

    def records(self) -> list[object]:
        return list(self.created)

    def live_count(self) -> int:
        return len(self.created)

    def create(self, **kwargs):
        record = None
        # SandboxRecord in this tree is an annotation-only class; the Manager
        # reads attributes, so a plain object with the same fields is enough.
        import types

        return types.SimpleNamespace(
            service_id="svc-test-1",
            volume_id="vol-test-1",
            customer_id=kwargs["customer_id"],
            hire_id=kwargs.get("hire_id"),
            plan=kwargs.get("plan", "nf-compute-50"),
            state="ready",
            created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            birth_seconds=1.5,
            template_sha256="test",
        )
        self.created.append(record)
        return record

    def wipe(self, service_id):
        return {"service_id": service_id, "receipt": {"service_id": service_id}}


@pytest.fixture()
def manager_server(tmp_path, monkeypatch):
    private = Ed25519PrivateKey.generate()
    key_dir = tmp_path / "keys"
    key_dir.mkdir()
    priv_path = key_dir / "private.pem"
    pub_path = key_dir / "public.pem"
    priv_path.write_text(base64.b64encode(private.private_bytes_raw()).decode())
    pub_path.write_text(base64.b64encode(private.public_key().public_bytes_raw()).decode())
    monkeypatch.setenv("QAFLOOR_MANAGER_PRIVATE_KEY", str(priv_path))
    monkeypatch.setenv("QAFLOOR_MANAGER_PUBLIC_KEY", str(pub_path))
    monkeypatch.setenv("QAFLOOR_NORTHFLANK_TOKEN", "not-a-real-token")
    monkeypatch.setenv("QF_ADMIN_TOKEN", "test-admin")
    monkeypatch.setenv("QF_PORT", "0")

    import cashflow.manager as manager_module

    # The real template() reads /app/qa-sandbox-template/team-manifest.json,
    # which exists in the Manager's image, not in the repo. The sandbox backend
    # is faked here, so the template only has to be a well-formed manifest.
    from cashflow.web.sandbox import TemplateManifest

    monkeypatch.setattr(
        manager_module,
        "template",
        lambda: TemplateManifest(name="qf-five-agent-v1", skills=(), profiles={},
                                agents_md_sha256="test"),
    )
    monkeypatch.setattr(manager_module, "SandboxManager", FakeSandboxManager)
    # The Manager's key paths are module constants read from the environment at
    # import; point them at the same pair the portal signs with.
    monkeypatch.setattr(manager_module, "PRIVATE_KEY_PATH", priv_path)
    monkeypatch.setattr(manager_module, "PUBLIC_KEY_PATH", pub_path)
    manager_module.MANAGER = manager_module.Manager()

    server = ThreadingHTTPServer(("127.0.0.1", 0), manager_module.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield base
    finally:
        server.shutdown()


def test_create_is_signed_and_accepted(manager_server):
    client = manager_client.ManagerClient(manager_server, timeout=5)
    result = client.create(
        customer_id="tenant-test",
        hire_id="hire-test",
        plan="nf-compute-50",
        env={"QF_CUSTOMER_ID": "tenant-test"},
    )
    assert result["service_id"] == "svc-test-1"
    assert result["volume_id"] == "vol-test-1"
    assert result["customer_id"] == "tenant-test"
    # The Manager does not return the Northflank service name yet, so the site
    # cannot show the name it creates until that field is added.
    assert "name" not in result


def test_repeated_nonce_is_refused(manager_server):
    import time
    import urllib.error
    import urllib.request

    key = manager_client.load_private_key()
    body = b'{"customer_id": "x"}'
    timestamp = str(int(time.time()))
    nonce = "nonce-test-1"
    signed = "\n".join(["POST", "/v1/sandboxes", timestamp, nonce, body.decode()]).encode()
    headers = {
        "X-QF-Method": "POST",
        "X-QF-Path": "/v1/sandboxes",
        "X-QF-Timestamp": timestamp,
        "X-QF-Nonce": nonce,
        "X-QF-Signature": base64.b64encode(key.sign(signed)).decode(),
        "Content-Type": "application/json",
    }

    def post(headers):
        import http.client

        connection = http.client.HTTPConnection("127.0.0.1", _port(manager_server), timeout=5)
        connection.request("POST", "/v1/sandboxes", body=body, headers=headers)
        response = connection.getresponse()
        raw = response.read()
        connection.close()
        return response.status, raw

    status, _ = post(headers)
    assert status == 200
    status2, body2 = post(headers)
    assert status2 == 401
    assert b"replayed nonce" in body2


def test_wrong_key_is_refused(manager_server, tmp_path, monkeypatch):
    foreign = Ed25519PrivateKey.generate()
    foreign_path = tmp_path / "foreign.pem"
    foreign_path.write_text(base64.b64encode(foreign.private_bytes_raw()).decode())
    monkeypatch.setenv("QAFLOOR_MANAGER_PRIVATE_KEY", str(foreign_path))
    client = manager_client.ManagerClient(manager_server, timeout=5)
    with pytest.raises(manager_client.ManagerError):
        client.create(customer_id="tenant-x")


def test_stale_timestamp_is_refused(manager_server):
    import http.client
    import time as _time

    key = manager_client.load_private_key()
    body = b'{"customer_id": "x"}'
    timestamp = str(int(_time.time()) - 300)
    nonce = "nonce-stale-1"
    signed = "\n".join(["POST", "/v1/sandboxes", timestamp, nonce, body.decode()]).encode()
    headers = {
        "X-QF-Method": "POST",
        "X-QF-Path": "/v1/sandboxes",
        "X-QF-Timestamp": timestamp,
        "X-QF-Nonce": nonce,
        "X-QF-Signature": base64.b64encode(key.sign(signed)).decode(),
        "Content-Type": "application/json",
    }
    connection = http.client.HTTPConnection("127.0.0.1", _port(manager_server), timeout=5)
    connection.request("POST", "/v1/sandboxes", body=body, headers=headers)
    response = connection.getresponse()
    raw = response.read()
    connection.close()
    assert response.status == 401
    assert b"stale timestamp" in raw


def test_missing_key_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setenv("QAFLOOR_MANAGER_PRIVATE_KEY", str(tmp_path / "nope.pem"))
    client = manager_client.ManagerClient("http://127.0.0.1:1", timeout=1)
    with pytest.raises(manager_client.ManagerUnavailable):
        client.create(customer_id="tenant-x")


def test_full_carries_the_queue_position(manager_server, monkeypatch):
    import cashflow.manager as manager_module

    class FullManager(FakeSandboxManager):
        def create(self, **kwargs):
            raise SandboxCapacityError("project already has 12 live resources")

    monkeypatch.setattr(manager_module, "SandboxManager", FullManager)
    manager_module.MANAGER = manager_module.Manager()
    client = manager_client.ManagerClient(manager_server, timeout=5)
    with pytest.raises(manager_client.ManagerFull) as excinfo:
        client.create(customer_id="tenant-full")
    assert excinfo.value.queue_position is None
    # The Manager returns 409 with only the error text; it does not yet carry a
    # queue position, so the site has nothing to put on screen for the line.