"""The portal's Manager-backed sandbox adapter, against the real Manager service.

The Manager's Northflank backend is faked so no token is used and no sandbox
is created. The Manager HTTP handler, its signing and its create/list are the
real ones. This proves the portal talks to the Manager the way it talks to the
sandbox backend, and that a wipe the Manager has not implemented is reported
as unsupported rather than silently done by the portal.
"""
from __future__ import annotations

import base64
import threading
import time
from http.server import ThreadingHTTPServer

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

# The Manager service is owned by another card and is not on main yet. These
# tests exercise the real Manager HTTP handler and skip, rather than pass on a
# stub, until that file is merged.
pytest.importorskip("cashflow.manager")

from cashflow.web import manager_client, manager_sandbox
from cashflow.web.sandbox import SandboxCapacityError


class FakeSandboxManager:
    def __init__(self, *args, **kwargs) -> None:
        self.created: list[object] = []

    def records(self) -> list[object]:
        return list(self.created)

    def live_count(self) -> int:
        return len(self.created)

    def create(self, **kwargs):
        record = type(
            "R",
            (),
            {
                "service_id": "svc-test-1",
                "volume_id": "vol-test-1",
                "customer_id": kwargs["customer_id"],
                "hire_id": kwargs.get("hire_id"),
                "plan": kwargs.get("plan", "nf-compute-50"),
                "state": "ready",
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "birth_seconds": 1.5,
                "template_sha256": "test",
            },
        )()
        self.created.append(record)
        return record

    def wipe(self, service_id):
        return {"service_id": service_id, "receipt": {"service_id": service_id}}


@pytest.fixture()
def manager_url(tmp_path, monkeypatch):
    private = Ed25519PrivateKey.generate()
    priv_path = tmp_path / "private.pem"
    pub_path = tmp_path / "public.pem"
    priv_path.write_text(base64.b64encode(private.private_bytes_raw()).decode())
    pub_path.write_text(base64.b64encode(private.public_key().public_bytes_raw()).decode())
    monkeypatch.setenv("QAFLOOR_MANAGER_PRIVATE_KEY", str(priv_path))
    monkeypatch.setenv("QAFLOOR_MANAGER_PUBLIC_KEY", str(pub_path))

    monkeypatch.setenv("QAFLOOR_NORTHFLANK_TOKEN", "not-a-real-token")
    monkeypatch.setenv("QF_ADMIN_TOKEN", "test-admin")

    import cashflow.manager as manager_module
    from cashflow.web.sandbox import TemplateManifest

    monkeypatch.setattr(
        manager_module,
        "template",
        lambda: TemplateManifest(name="qf-five-agent-v1", skills=(), profiles={},
                                agents_md_sha256="test"),
    )
    monkeypatch.setattr(manager_module, "SandboxManager", FakeSandboxManager)
    monkeypatch.setattr(manager_module, "PRIVATE_KEY_PATH", priv_path)
    monkeypatch.setattr(manager_module, "PUBLIC_KEY_PATH", pub_path)
    manager_module.MANAGER = manager_module.Manager()

    server = ThreadingHTTPServer(("127.0.0.1", 0), manager_module.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()


def test_adapter_creates_through_the_manager(manager_url, monkeypatch):
    monkeypatch.setenv("QAFLOOR_MANAGER_URL", manager_url)
    client = manager_client.ManagerClient(manager_url, timeout=5)
    adapter = manager_sandbox.ManagerSandboxAdapter(client)
    record = adapter.create(customer_id="tenant-1", hire_id="hire-1")
    assert record.service_id == "svc-test-1"
    assert adapter.live_count() == 1
    assert [r["service_id"] for r in adapter.list()] == ["svc-test-1"]


def test_adapter_wipe_is_reported_not_faked(manager_url, monkeypatch):
    monkeypatch.setenv("QAFLOOR_MANAGER_URL", manager_url)
    client = manager_client.ManagerClient(manager_url, timeout=5)
    adapter = manager_sandbox.ManagerSandboxAdapter(client)
    adapter.create(customer_id="tenant-2", hire_id="hire-2")
    with pytest.raises(manager_client.ManagerUnsupported) as excinfo:
        adapter.wipe("tenant-2")
    assert "wipe" in str(excinfo.value)


def test_adapter_refuses_to_wipe_a_tenant_it_cannot_see(manager_url, monkeypatch):
    monkeypatch.setenv("QAFLOOR_MANAGER_URL", manager_url)
    client = manager_client.ManagerClient(manager_url, timeout=5)
    adapter = manager_sandbox.ManagerSandboxAdapter(client)
    with pytest.raises(manager_client.ManagerUnsupported):
        adapter.wipe("tenant-not-there")


def test_capacity_error_surfaces_through_the_adapter(manager_url, monkeypatch):
    import cashflow.manager as manager_module

    class Full(FakeSandboxManager):
        def create(self, **kwargs):
            raise SandboxCapacityError("project already has 12 live resources")

    monkeypatch.setattr(manager_module, "SandboxManager", Full)
    manager_module.MANAGER = manager_module.Manager()
    monkeypatch.setenv("QAFLOOR_MANAGER_URL", manager_url)
    adapter = manager_sandbox.ManagerSandboxAdapter(
        manager_client.ManagerClient(manager_url, timeout=5)
    )
    with pytest.raises(manager_client.ManagerFull):
        adapter.create(customer_id="tenant-full")