"""Lane B: the sandbox lifecycle, the judge pool and the wipe gate.

Unit tests use a fake Northflank client. No real API call happens here.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import os
import subprocess
import time

import pytest

from cashflow.expiry_sweep import ExpirySweep
from cashflow.tenancy import TenantStore
from cashflow.web import sandbox as sandbox_module
from cashflow.web.sandbox import (
    AGENTS,
    ALLOWED_TOOLSETS,
    DELEGATION_BACKEND,
    JUDGE_CUSTOMER_PREFIX,
    HttpNorthflankClient,
    NorthflankError,
    IMAGE,
    MAX_ALIVE,
    PLAN_1GB,
    PLAN_2GB,
    PROJECT,
    JUDGE_READY,
    SandboxCapacityError,
    SandboxError,
    SandboxManager,
    SandboxRecord,
    SandboxSpec,
    template_startup_command,
    template_verifier_script,
    wipe_tenant_data,
    TemplateError,
    WipeRefused,
    ProfileSpec,
    TemplateManifest,
    template_from_spec,
)


def manifest(toolsets_for_lead=None, extra_tools=None) -> TemplateManifest:
    lead_tools = tuple(toolsets_for_lead or ALLOWED_TOOLSETS)
    profiles = {
        "lead": ProfileSpec("lead", ("cfo-lead", "cfo-financial-strategy"), lead_tools, True),
        "cash": ProfileSpec("cash", ("cfo-cash-flow-analyst", "cfo-financial-analyst"),
                           ("session_search", "skills", "qafloor"), False),
        "invoices": ProfileSpec("invoices", ("cfo-receivables", "cfo-payables"),
                               ("session_search", "skills", "qafloor"), False),
        "forecast": ProfileSpec("forecast", ("cfo-forecasting", "cfo-risk-analyst"),
                               ("session_search", "skills", "qafloor"), False),
        "controller": ProfileSpec("controller", ("cfo-verification", "cfo-operations"),
                                ("session_search", "skills", "qafloor"), False),
    }
    if extra_tools:
        lead_tools = lead_tools + tuple(extra_tools)
        profiles["lead"] = ProfileSpec("lead", profiles["lead"].skills, lead_tools, True)
    return TemplateManifest(
        name="qf-five-agent-v1",
        skills=("cfo-lead", "cfo-cash-flow-analyst", "cfo-financial-analyst",
                "cfo-receivables", "cfo-payables", "cfo-forecasting",
                "cfo-risk-analyst", "cfo-verification", "cfo-operations",
                "cfo-financial-strategy"),
        profiles=profiles,
        agents_md_sha256="0" * 64,
        delegation_backend=DELEGATION_BACKEND,
        delegation_profiles=AGENTS,
    )


class FakeNorthflank:
    """In-memory Northflank: ready immediately, gone on delete."""

    def __init__(self, ready_delay: float = 0.0, live_extra: int = 0,
                 fail_next_delete: bool = False) -> None:
        self.services: dict[str, dict] = {}
        self.volumes: dict[str, dict] = {}
        self.created_payloads: list[dict] = []
        self.deleted: list[str] = []
        self.ready_delay = ready_delay
        self.fail_next_delete = fail_next_delete
        self._seq = 0
        self._ids = set()
        for _ in range(live_extra):
            self._seq += 1
            self.services[f"qf-extra-{self._seq}"] = {
                "id": f"qf-extra-{self._seq}",
                "deployment": {"instances": 1},
                "status": {"deployment": {"status": "COMPLETED"}},
            }

    def list_services(self, project: str) -> list[dict]:
        return list(self.services.values())

    def list_volumes(self, project: str) -> list[dict]:
        return list(self.volumes.values())

    def create_volume(self, project: str, spec: dict) -> dict:
        volume_id = spec["name"]
        self.volumes[volume_id] = {
            "id": volume_id,
            "size_gb": spec.get("size_gb"),
            "access_mode": spec.get("access_mode"),
        }
        return {"id": volume_id}

    def attach_volume(self, project: str, volume_id: str, service_id: str) -> dict:
        return {"ok": True}

    def create_service(self, project: str, spec: dict) -> dict:
        if self.ready_delay:
            time.sleep(self.ready_delay)
        self.created_payloads.append(spec)
        import uuid

        service_id = "qf-svc-" + uuid.uuid4().hex[:12]
        self.services[service_id] = {
            "id": service_id,
            "deployment": {"instances": 1},
            "status": {"deployment": {"status": "COMPLETED"}},
        }
        return {"id": service_id}

    def get_service(self, project: str, service_id: str) -> dict:
        if service_id not in self.services:
            raise NorthflankError(404, {"error": "not found"})
        return {"data": self.services[service_id]}

    def get_volume(self, project: str, volume_id: str) -> dict:
        if volume_id not in self.volumes:
            raise NorthflankError(404, {"error": "not found"})
        return {"data": self.volumes[volume_id]}

    def pause_service(self, project: str, service_id: str) -> dict:
        self.services[service_id]["status"]["deployment"]["status"] = "PAUSED"
        self.services[service_id]["deployment"]["instances"] = 0
        return {}

    def resume_service(self, project: str, service_id: str) -> dict:
        self.services[service_id]["status"]["deployment"]["status"] = "COMPLETED"
        self.services[service_id]["deployment"]["instances"] = 1
        return {}

    def delete_service(self, project: str, service_id: str) -> None:
        if self.fail_next_delete:
            self.fail_next_delete = False
            raise NorthflankError(500, {"error": "temporary failure"})
        self.services.pop(service_id, None)
        self.deleted.append("service:" + service_id)

    def delete_volume(self, project: str, volume_id: str) -> None:
        self.volumes.pop(volume_id, None)
        self.deleted.append("volume:" + volume_id)


def make_manager(**kwargs) -> tuple[SandboxManager, FakeNorthflank]:
    client = kwargs.pop("client", FakeNorthflank())
    manager = SandboxManager(
        client,
        project=PROJECT,
        template=manifest(),
        state_path=None,
        **kwargs,
    )
    return manager, client


def test_allowlist_accepts_only_the_five_toolsets() -> None:
    template = manifest()
    assert set().union(*(p.toolsets for p in template.profiles.values())) <= ALLOWED_TOOLSETS
    assert template.validate() is template


def test_allowlist_rejects_a_forbidden_tool() -> None:
    with pytest.raises(TemplateError, match="outside the allow-list"):
        manifest(extra_tools=("terminal",)).validate()


def test_allowlist_rejects_a_second_delegator() -> None:
    profiles = {
        "lead": ProfileSpec("lead", ("cfo-lead",), ALLOWED_TOOLSETS, True),
        "cash": ProfileSpec("cash", ("cfo-cash-flow-analyst",), ALLOWED_TOOLSETS, True),
        "invoices": ProfileSpec("invoices", ("cfo-receivables",), ("skills",), False),
        "forecast": ProfileSpec("forecast", ("cfo-forecasting",), ("skills",), False),
        "controller": ProfileSpec("controller", ("cfo-verification",), ("skills",), False),
    }
    with pytest.raises(TemplateError, match="only the lead may delegate"):
        TemplateManifest(
            "bad", (), profiles, "0" * 64,
            delegation_backend=DELEGATION_BACKEND,
            delegation_profiles=AGENTS,
        ).validate()


def test_create_spec_has_no_port_and_one_single_writer_volume() -> None:
    manager, client = make_manager()
    record = manager.create(customer_id="cust-1", hire_id="hire-1")
    assert record.birth_seconds >= 0
    payload = client.created_payloads[-1]
    assert payload["deployment"]["external"]["imagePath"] == IMAGE
    assert payload["deployment"]["ports"] == []
    assert payload["deployment"]["docker"]["customCommand"] == template_startup_command("0" * 64)
    assert record.template_sha256 == "0" * 64
    assert set(payload) <= {"name", "description", "billing", "deployment", "createOptions"}
    assert client.list_volumes(PROJECT)[0]["size_gb"] == 10
    assert len(client.list_volumes(PROJECT)) == 1


def test_create_refuses_above_the_twelve_cap() -> None:
    manager, client = make_manager(client=FakeNorthflank(live_extra=MAX_ALIVE))
    with pytest.raises(SandboxCapacityError, match="cap 12"):
        manager.create(customer_id="cust-full")
    assert client.created_payloads == []


def test_pause_resume_and_list() -> None:
    manager, _ = make_manager()
    record = manager.create(customer_id="cust-2")
    assert manager.list()[0].state == "ready"
    paused = manager.pause(record.service_id)
    assert paused.state == "paused"
    resumed = manager.resume(record.service_id)
    assert resumed.state == "ready"
    assert [r.service_id for r in manager.list()] == [record.service_id]


def test_wipe_refuses_an_active_hire() -> None:
    manager, client = make_manager()
    record = manager.create(customer_id="cust-live", hire_id="hire-live")
    calls = []

    def data_wiper(tenant_id, *, reason, actor, is_demo):
        calls.append(tenant_id)
        return {"receipt_id": "data-1"}

    manager._data_wiper = data_wiper
    with pytest.raises(WipeRefused, match="not ended"):
        manager.wipe(
            "cust-live",
            reason="hire_expired",
            hire_ends_at=time.time() + 3600,
            is_demo=False,
            actor="test",
        )
    assert calls == []
    assert record.service_id in client.services


def test_wipe_refuses_a_missing_hire_date() -> None:
    manager, _ = make_manager()
    with pytest.raises(WipeRefused, match="no hire end date"):
        manager.wipe("cust-none", reason="demo", hire_ends_at=None, is_demo=False)


def test_wipe_deletes_service_disk_data_and_leaves_receipt() -> None:
    manager, client = make_manager()
    record = manager.create(customer_id="cust-done", hire_id="hire-done")
    wiped = []

    def data_wiper(tenant_id, *, reason, actor, is_demo):
        wiped.append((tenant_id, reason, is_demo))
        return {"receipt_id": "data-receipt-1", "deleted": ["users", "sessions", "chat"]}

    manager._data_wiper = data_wiper
    receipt = manager.wipe(
        "cust-done",
        reason="hire_expired",
        hire_ends_at=time.time() - 60,
        is_demo=False,
        actor="test",
    )
    assert wiped == [("cust-done", "hire_expired", False)]
    assert receipt["sandboxes"]["services"] == [record.service_id]
    assert receipt["sandboxes"]["volumes"] == [record.volume_id]
    assert receipt["data"]["receipt_id"] == "data-receipt-1"
    assert receipt["receipt_id"].startswith("rcpt_")
    assert record.service_id not in client.services
    assert record.volume_id not in client.volumes
    assert manager.list() == []


def test_wipe_demo_copy_without_a_hire_is_allowed() -> None:
    manager, _ = make_manager()
    record = manager.create(customer_id="demo-1", demo=True)
    receipt = manager.wipe(
        "demo-1", reason="test_copy", hire_ends_at=None, is_demo=True, actor="test"
    )
    assert receipt["sandboxes"]["services"] == [record.service_id]


def _fill(manager: SandboxManager, count: int, prefix: str = "judge") -> None:
    for index in range(count):
        manager.reserve(f"{prefix}-{index}")


def test_judge_pool_keeps_two_ready_and_caps_at_twelve() -> None:
    manager, _ = make_manager()
    # Two ready judge sandboxes are held back for the judges.
    ready_ids = []
    for _ in range(JUDGE_READY):
        ready_ids.append(manager.create(customer_id="judge-pool", demo=True).service_id)
    assert len([r for r in manager.list() if r.state == "ready"]) == JUDGE_READY

    first = manager.reserve("judge-a")
    assert first["sandbox"] is not None
    assert first["sandbox"].service_id in ready_ids
    assert first["queue_position"] is None
    assert first["recorded_run"] is False

    # Fill to the cap of twelve, all in use, none ready.
    _fill(manager, MAX_ALIVE - 1, prefix="judge-live")
    assert len(manager.list()) == MAX_ALIVE
    assert [r.state for r in manager.list()].count("ready") == 0
    full = manager.reserve("judge-b")
    assert full["sandbox"] is None
    assert full["queue_position"] == MAX_ALIVE + 1
    assert full["recorded_run"] is True
    assert full["live"] is False
    assert full["recorded_run_path"].endswith("recorded_run/demo-a")


def test_recorded_run_is_labelled_and_never_live() -> None:
    manager, _ = make_manager()
    _fill(manager, MAX_ALIVE)
    result = manager.reserve("judge-last")
    assert result["recorded_run"] is True
    assert result["live"] is False
    assert result["queue_position"] == MAX_ALIVE + 1


def test_reap_wipes_only_ready_sandboxes_idle_twenty_four_hours() -> None:
    manager, client = make_manager()
    idle = manager.create(customer_id="idle-judge", demo=True)
    idle.last_used_at = time.time() - 25 * 3600
    fresh = manager.create(customer_id="fresh-judge", demo=True)
    fresh.last_used_at = time.time()
    receipts = manager.reap()
    assert [r["tenant_id"] for r in receipts] == ["idle-judge"]
    assert idle.service_id not in client.services
    assert fresh.service_id in client.services


def test_two_sandboxes_have_separate_disks_and_never_share_one() -> None:
    manager, client = make_manager()
    first = manager.create(customer_id="iso-a", demo=True)
    second = manager.create(customer_id="iso-b", demo=True)
    assert first.volume_id != second.volume_id
    volumes = {v["id"] for v in client.list_volumes(PROJECT)}
    assert first.volume_id in volumes and second.volume_id in volumes
    assert len(volumes) == 2
    # Both payloads are single-writer: one volume each, no shared volume id,
    # and both records carry the same lane A template hash.
    for payload in client.created_payloads:
        assert payload["deployment"]["ports"] == []
        assert payload["deployment"]["external"]["imagePath"] == IMAGE
    assert first.template_sha256 == second.template_sha256 == "0" * 64
    assert first.service_id != second.service_id
    assert first.volume_id != second.volume_id


def test_one_gb_is_the_default_plan_and_two_gb_is_available() -> None:
    assert PLAN_1GB == "nf-compute-50"
    assert PLAN_2GB == "nf-compute-100-2"
    manager, client = make_manager()
    record = manager.create(customer_id="plan-1gb", plan=PLAN_1GB)
    assert record.plan == PLAN_1GB
    record2 = manager.create(customer_id="plan-2gb", plan=PLAN_2GB)
    assert record2.plan == PLAN_2GB
    assert len(client.created_payloads) == 2


def test_template_from_spec_enforces_the_allowlist() -> None:
    spec = {
        "name": "qf-five-agent-v1",
        "skills": ("cfo-lead", "cfo-cash-flow-analyst"),
        "agents_md_sha256": "ab" * 32,
        "profiles": {
            "lead": {"skills": ["cfo-lead"], "toolsets": sorted(ALLOWED_TOOLSETS),
                     "delegates": True},
            "cash": {"skills": ["cfo-cash-flow-analyst"],
                     "toolsets": ["session_search", "skills", "qafloor"],
                     "delegates": False},
            "invoices": {"skills": [], "toolsets": ["skills"], "delegates": False},
            "forecast": {"skills": [], "toolsets": ["skills"], "delegates": False},
            "controller": {"skills": [], "toolsets": ["skills"], "delegates": False},
        },
        "delegation": {"backend": "profile_routes", "allowlist": list(AGENTS)},
    }
    template = template_from_spec(spec)
    assert template.name == "qf-five-agent-v1"
    bad = json_roundtrip(spec)
    bad["profiles"]["lead"]["toolsets"] = sorted(ALLOWED_TOOLSETS | {"web"})
    with pytest.raises(TemplateError):
        template_from_spec(bad)


def json_roundtrip(spec: dict) -> dict:
    import json

    return json.loads(json.dumps(spec))


def test_record_serialises_for_state() -> None:
    record = SandboxRecord(
        service_id="s1", volume_id="v1", customer_id="c", hire_id=None,
        plan=PLAN_1GB, state="ready", created_at="2027-01-01T00:00:00Z",
        birth_seconds=1.5, template_sha256="ab" * 32,
    )
    assert record.birth_seconds == 1.5
    assert record.state == "ready"

class _FakeTenantStore:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str, bool]] = []

    def expire_tenant(self, tenant_id, *, reason, actor, force):
        self.calls.append((tenant_id, reason, actor, force))
        return {"receipt_id": "receipt-1", "tenant_id": tenant_id}

    def close(self):
        pass


def test_wipe_data_removes_tenant_files_and_expires(tmp_path) -> None:
    data_root = tmp_path / "tenants"
    tenant_dir = data_root / "t1"
    tenant_dir.mkdir(parents=True)
    (tenant_dir / "credentials.json").write_text('{"model_key": "secret"}')
    (tenant_dir / "memory.sqlite3").write_bytes(b"x")
    store = _FakeTenantStore()
    receipt = wipe_tenant_data(
        "t1", reason="hire_expired", actor="director", is_demo=False,
        store=store, data_root=data_root,
    )
    assert not tenant_dir.exists()
    assert "t1/credentials.json" in receipt["files_removed"]
    assert receipt["receipt_id"] == "receipt-1"
    assert store.calls == [("t1", "hire_expired", "director", False)]


def test_wipe_data_forces_a_demo_copy(tmp_path) -> None:
    data_root = tmp_path / "tenants"
    tenant_dir = data_root / "demo1"
    tenant_dir.mkdir(parents=True)
    (tenant_dir / "files.txt").write_text("x")
    store = _FakeTenantStore()
    wipe_tenant_data(
        "demo1", reason="test_copy", actor="director", is_demo=True,
        store=store, data_root=data_root,
    )
    assert not tenant_dir.exists()
    assert store.calls == [("demo1", "test_copy", "director", True)]


def test_wipe_data_without_store_reports_skipped(tmp_path) -> None:
    receipt = wipe_tenant_data(
        "t1", reason="hire_expired", actor="director", is_demo=False,
        store=None, data_root=tmp_path / "tenants",
    )
    assert receipt["skipped"] == "no tenant store"


# ---------------------------------------------------------------- DFWM fixes


def test_wipe_has_no_force_parameter() -> None:
    """The force bypass is gone: the gate is the only way into a wipe."""
    assert "force" not in inspect.signature(SandboxManager.wipe).parameters


def test_wipe_sandboxes_refuses_an_active_hire() -> None:
    """The expiry-facing entry point is gated too, not just wipe()."""
    manager, client = make_manager()
    record = manager.create(customer_id="cust-live-2", hire_id="hire-live-2")
    with pytest.raises(WipeRefused, match="not ended"):
        manager.wipe_sandboxes(
            "cust-live-2",
            reason="hire_expired",
            hire_ends_at=time.time() + 3600,
            is_demo=False,
            actor="test",
        )
    assert record.service_id in client.services
    assert record.volume_id in client.volumes


def test_create_volume_spec_declares_readwriteonce() -> None:
    manager, client = make_manager()
    manager.create(customer_id="cust-rwo")
    volume = client.list_volumes(PROJECT)[0]
    assert volume["access_mode"] == "ReadWriteOnce"


def test_http_volume_payload_carries_readwriteonce() -> None:
    captured = {}

    class RecordingClient(HttpNorthflankClient):
        def _request(self, method, path, payload=None):
            captured["payload"] = payload
            return 200, {"data": {"id": "vol-1"}}

    client = RecordingClient("token")
    created = client.create_volume(
        PROJECT,
        {"name": "qf-x", "size_gb": 10, "access_mode": "ReadWriteOnce"},
    )
    assert created["id"] == "vol-1"
    assert captured["payload"]["spec"]["accessMode"] == "ReadWriteOnce"


def test_payload_declares_no_ports_and_the_default_command_starts_no_listener() -> None:
    """No startup script exists in this lane, so the default command is the
    listener check: it starts no process that binds a port, and the payload
    declares an empty port list. An entrypoint added later must bind
    127.0.0.1 only."""
    manager, client = make_manager()
    manager.create(customer_id="cust-noport")
    payload = client.created_payloads[-1]
    assert payload["deployment"]["ports"] == []
    expected = template_startup_command(manager.template.agents_md_sha256)
    assert payload["deployment"]["docker"]["customCommand"] == expected
    assert "0.0.0.0" not in json.dumps(payload)


class _Clock:
    def __init__(self, start: float = 1_800_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_expiry_fixture(tmp_path, monkeypatch, *, fail_next_delete=False):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(tmp_path / "audit.jsonl"))
    clock = _Clock()
    client = FakeNorthflank(fail_next_delete=fail_next_delete)
    manager = SandboxManager(
        client,
        project=PROJECT,
        template=manifest(),
        state_path=None,
        now=clock,
    )
    store = TenantStore(tmp_path / "tenants.db", clock=clock,
                        sandbox_manager=manager)
    tenant = store.create_tenant("Acme", daily_qa_quota=5, ttl_days=30)
    record = manager.create(customer_id=tenant["id"], hire_id="hire-1")
    store.hire_tenant(tenant["id"], 1)
    return store, manager, client, tenant, record, clock


def test_app_builds_one_shared_manager(tmp_path, monkeypatch):
    """The app builds one manager and the director routes share it with the sweep."""
    from cashflow.web import sandbox as sandbox_module

    import cashflow.web.app as app_module

    monkeypatch.setenv("QAFLOOR_NORTHFLANK_TOKEN", "test-token")
    monkeypatch.setenv("QAFLOOR_SANDBOX_STATE", str(tmp_path / "sandboxes.json"))
    monkeypatch.delenv("QAFLOOR_SANDBOX_PROJECT", raising=False)
    manager = app_module._build_sandbox_manager()
    assert manager is not None
    assert manager.project == sandbox_module.PROJECT
    app_module._set_shared_sandbox_manager(manager)
    assert app_module.Handler._sandbox_manager(object()) is manager


def test_build_manager_returns_none_without_a_token(tmp_path, monkeypatch):
    """Fail closed: no token means no manager and no sweep, not a silent tenant-only sweep."""
    from cashflow.web import sandbox as sandbox_module

    monkeypatch.delenv("QAFLOOR_NORTHFLANK_TOKEN", raising=False)
    monkeypatch.setattr(sandbox_module, "read_demo_env", lambda name: "")
    import cashflow.web.app as app_module

    assert app_module._build_sandbox_manager() is None


def test_expired_hire_wipes_its_sandbox_and_leaves_a_receipt(tmp_path, monkeypatch):
    store, manager, client, tenant, record, clock = make_expiry_fixture(
        tmp_path, monkeypatch)
    clock.advance(2 * 86400)

    report = ExpirySweep(store, interval=300).tick()

    assert report.ok, report.errors
    assert report.deleted == [tenant["id"]]
    assert record.service_id not in client.services
    assert record.volume_id not in client.volumes
    assert manager.list() == []
    receipt = store.deletion_receipt(tenant["id"])
    assert receipt is not None
    assert receipt["sandbox_wiped"] is True
    assert receipt["sandbox"]["receipt_id"].startswith("rcpt_")
    assert record.service_id in receipt["sandbox"]["sandboxes"]["services"]
    assert record.volume_id in receipt["sandbox"]["sandboxes"]["volumes"]


def test_expired_hire_retries_the_sandbox_wipe_after_a_transient_failure(
    tmp_path, monkeypatch
):
    store, manager, client, tenant, record, clock = make_expiry_fixture(
        tmp_path, monkeypatch, fail_next_delete=True)
    clock.advance(2 * 86400)

    first = ExpirySweep(store, interval=300).tick()

    assert not first.ok
    assert any("sandbox" in error for error in first.errors)
    receipt = store.deletion_receipt(tenant["id"])
    assert receipt["sandbox_wiped"] is False
    assert record.service_id in client.services

    second = ExpirySweep(store, interval=300).tick()

    assert second.ok, second.errors
    assert record.service_id not in client.services
    assert record.volume_id not in client.volumes
    assert store.deletion_receipt(tenant["id"])["sandbox_wiped"] is True


# ---------------------------------------------------------------- Lane B-2b


def _spec_with_delegation(backend: str, profiles: tuple[str, ...]) -> dict:
    spec = {
        "name": "qf-five-agent-v1",
        "skills": ("cfo-lead", "cfo-cash-flow-analyst"),
        "agents_md_sha256": "ab" * 32,
        "profiles": {
            "lead": {"skills": ["cfo-lead"], "toolsets": sorted(ALLOWED_TOOLSETS),
                     "delegates": True},
            "cash": {"skills": ["cfo-cash-flow-analyst"],
                     "toolsets": ["session_search", "skills", "qafloor"],
                     "delegates": False},
            "invoices": {"skills": [], "toolsets": ["skills"], "delegates": False},
            "forecast": {"skills": [], "toolsets": ["skills"], "delegates": False},
            "controller": {"skills": [], "toolsets": ["skills"], "delegates": False},
        },
        "delegation": {"backend": backend, "allowlist": list(profiles)},
    }
    return spec


def test_live_count_ignores_non_sandbox_services() -> None:
    manager, client = make_manager()
    client.services["monitoring-db"] = {
        "id": "monitoring-db",
        "name": "monitoring-db",
        "deployment": {"instances": 1},
        "status": {"deployment": {"status": "COMPLETED"}},
    }
    assert manager.live_count() == 0
    manager.create(customer_id="cap-seed")
    for index in range(MAX_ALIVE - 1):
        manager.create(customer_id=f"cap-{index}")
    assert manager.live_count() == MAX_ALIVE
    with pytest.raises(SandboxCapacityError, match="cap 12"):
        manager.create(customer_id="cap-full")
    # The monitor is still there and still not counted.
    assert "monitoring-db" in client.services


def test_wipe_wipes_data_while_the_volume_is_mounted() -> None:
    manager, client = make_manager()
    record = manager.create(customer_id="cust-order", hire_id="hire-order")
    seen = []

    def data_wiper(tenant_id, *, reason, actor, is_demo):
        seen.append((tenant_id, record.service_id in client.services,
                     record.volume_id in client.volumes))
        return {"receipt_id": "data-order"}

    manager._data_wiper = data_wiper
    receipt = manager.wipe(
        "cust-order", reason="hire_expired",
        hire_ends_at=time.time() - 60, is_demo=False, actor="test",
    )
    assert seen == [("cust-order", True, True)]
    assert receipt["data_ok"] is True
    assert receipt["data"]["receipt_id"] == "data-order"
    assert record.service_id not in client.services
    assert record.volume_id not in client.volumes


def test_wipe_writes_a_receipt_when_the_data_wiper_fails() -> None:
    manager, client = make_manager()
    record = manager.create(customer_id="cust-wiperfail", hire_id="hire-wipe")

    def boom(tenant_id, *, reason, actor, is_demo):
        raise RuntimeError("wiper exploded")

    manager._data_wiper = boom
    receipt = manager.wipe(
        "cust-wiperfail", reason="hire_expired",
        hire_ends_at=time.time() - 60, is_demo=False, actor="test",
    )
    assert receipt["data_ok"] is False
    assert "wiper exploded" in receipt["data"]["error"]
    assert record.service_id not in client.services
    assert record.volume_id not in client.volumes
    assert manager.list() == []


def test_template_verifier_refuses_a_swapped_agents_md(tmp_path) -> None:
    agents = tmp_path / "AGENTS.md"
    agents.write_text("the shared rules\n", encoding="utf-8")
    good = hashlib.sha256(agents.read_bytes()).hexdigest()
    env = {**os.environ, "QF_AGENTS_MD": str(agents)}
    result = subprocess.run(["/bin/sh", "-c", template_verifier_script(good)],
                            env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    bad = {**env, "QF_TEMPLATE_SHA256": "0" * 64}
    result = subprocess.run(["/bin/sh", "-c", template_verifier_script(good)],
                            env=bad, capture_output=True, text=True)
    assert result.returncode != 0
    assert "does not match the template hash" in result.stderr


def test_default_command_verifies_the_hash_before_it_starts() -> None:
    manager, client = make_manager()
    manager.create(customer_id="cust-verify")
    command = client.created_payloads[-1]["deployment"]["docker"]["customCommand"]
    assert command == template_startup_command(manager.template.agents_md_sha256)
    assert "exec sleep infinity" in command
    assert "sha256sum" in command
    # The expected hash is in the command, so the check works even when the
    # container gets no environment from the manager.
    assert manager.template.agents_md_sha256 in command
    # An environment value wins, so a caller can correct a template.
    override = {**os.environ, "QF_TEMPLATE_SHA256": "0" * 64}
    result = subprocess.run(["/bin/sh", "-c", command], env=override,
                            capture_output=True, text=True)
    assert result.returncode != 0


def test_allowlist_is_the_only_gate_and_rejects_shell() -> None:
    for tool in ("shell", "http", "docker", "terminal", "exec"):
        with pytest.raises(TemplateError, match="outside the allow-list"):
            manifest(extra_tools=(tool,)).validate()
    assert not hasattr(sandbox_module, "FORBIDDEN_TOOLSETS")


def test_judge_ids_use_a_prefix_no_tenant_can_hold() -> None:
    manager, client = make_manager()
    with pytest.raises(SandboxError, match="reserved judge namespace"):
        manager.create(customer_id=f"{JUDGE_CUSTOMER_PREFIX}:alice")
    judge = manager.reserve("alice")
    assert judge["sandbox"].customer_id == f"{JUDGE_CUSTOMER_PREFIX}:alice"
    tenant = manager.create(customer_id="judge:alice")
    manager.wipe(judge["sandbox"].customer_id, reason="judge_idle_24h",
                 hire_ends_at=None, is_demo=True, actor="system")
    assert tenant.service_id in client.services
    assert judge["sandbox"].service_id not in client.services


def test_reap_continues_after_one_wipe_fails() -> None:
    manager, client = make_manager()
    first = manager.create(customer_id="reap-bad", demo=True)
    first.last_used_at = time.time() - 25 * 3600
    second = manager.create(customer_id="reap-good", demo=True)
    second.last_used_at = time.time() - 25 * 3600
    third = manager.create(customer_id="reap-good-2", demo=True)
    third.last_used_at = time.time() - 25 * 3600
    client.fail_next_delete = True

    receipts = manager.reap()

    assert len(receipts) == 3
    errors = [r for r in receipts if "error" in r]
    cleaned = [r for r in receipts if "receipt" in r]
    assert len(errors) == 1
    assert len(cleaned) == 2
    assert first.service_id in client.services
    assert second.service_id not in client.services
    assert third.service_id not in client.services


def test_reap_does_not_pass_a_zero_hire_date() -> None:
    source = inspect.getsource(SandboxManager.reap)
    assert "hire_ends_at=0" not in source
    manager, client = make_manager()
    idle = manager.create(customer_id="idle-sentinel", demo=True)
    idle.last_used_at = time.time() - 25 * 3600
    receipts = manager.reap()
    assert receipts[0]["receipt"]["data_ok"] is True
    assert idle.service_id not in client.services


def test_payload_refuses_any_published_port() -> None:
    manager, client = make_manager()
    manager.create(customer_id="cust-port")
    spec = SandboxSpec(
        project=PROJECT, image=IMAGE, plan=PLAN_1GB, volume_gb=10,
        template=manifest(), command="sleep infinity",
        name="qf-port", ports=("8080:80",),
    )
    with pytest.raises(SandboxError, match="must not publish a port"):
        spec.payload()
    payload = client.created_payloads[-1]
    assert "ports" in payload["deployment"]
    assert payload["deployment"]["ports"] == []


def test_template_rejects_a_non_profile_routes_delegation_backend() -> None:
    spec = _spec_with_delegation("unrestricted", AGENTS)
    with pytest.raises(TemplateError, match="backend must be profile_routes"):
        template_from_spec(spec)


def test_template_rejects_a_delegation_allowlist_that_is_not_the_four_agents() -> None:
    spec = _spec_with_delegation("profile_routes", ("cash",))
    with pytest.raises(TemplateError, match="allow-list must be exactly the four agents"):
        template_from_spec(spec)


def test_template_accepts_profile_routes_with_the_four_agents() -> None:
    spec = _spec_with_delegation("profile_routes", AGENTS)
    template = template_from_spec(spec)
    assert template.delegation_backend == "profile_routes"
    assert template.delegation_profiles == AGENTS


def test_template_reads_the_delegation_from_the_lead_profile_config() -> None:
    spec = _spec_with_delegation("profile_routes", AGENTS)
    spec["profiles"]["lead"]["delegation"] = {
        "backend": "profile_routes",
        "backends": {
            "profile_routes": {
                "profiles": [{"name": name} for name in AGENTS],
            }
        },
    }
    spec.pop("delegation")
    assert template_from_spec(spec).delegation_profiles == AGENTS


def test_startup_command_passes_the_check_and_reaches_the_start(tmp_path) -> None:
    agents = tmp_path / "AGENTS.md"
    agents.write_text("the shared rules\n", encoding="utf-8")
    digest = hashlib.sha256(agents.read_bytes()).hexdigest()
    command = template_startup_command(digest, start_command="true")
    env = {**os.environ, "QF_AGENTS_MD": str(agents)}
    result = subprocess.run(["/bin/sh", "-c", command], env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
import json
import os
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = Path(os.environ.get("QF_TEMPLATE_DIR", REPO / "qa-sandbox-template"))
QA_TEMPLATE = REPO / "qa-template"
sys.path.insert(0, str(TEMPLATE))
sys.path.insert(0, str(TEMPLATE / "tools"))
sys.path.insert(0, str(QA_TEMPLATE))

try:
    from build_team import build, validate_route  # noqa: E402
except ImportError:  # the pre-fix template has no route guard
    from build_team import build  # noqa: E402

    def validate_route(manifest, profile):
        raise AssertionError("the delegation route guard is not implemented")

try:
    from team_spec import (  # noqa: E402
        AGENTS,
        FORBIDDEN_TOOLS,
        SPECIALIST_FORBIDDEN,
        SPECIALIST_TOOLS,
    )
except ImportError:  # the pre-fix template has no specialist forbidden list
    from team_spec import (  # noqa: E402
        AGENTS,
        FORBIDDEN_TOOLS,
        SPECIALIST_TOOLS,
    )

    SPECIALIST_FORBIDDEN = ()

try:
    from confined_read import UploadPathRefused, read_upload, resolve_upload  # noqa: E402
except ImportError:  # the pre-fix template has no confined read
    class UploadPathRefused(Exception):
        pass

    def resolve_upload(root, user_path):
        raise AssertionError("the confined read is not implemented")

    def read_upload(root, user_path, max_bytes=None):
        raise AssertionError("the confined read is not implemented")

from qafloor_bridge import call_bridge as bridge_call  # noqa: E402


def _plugin_parent() -> Path:
    override = os.environ.get("QF_PLUGIN_PARENT")
    if override:
        return Path(override)
    for candidate in (REPO.parents[i] for i in range(1, 8)):
        plugins = candidate / ".hermes" / "plugins"
        if (plugins / "advanced-delegation").is_dir():
            return plugins
    vendored = TEMPLATE / "vendor" / "advanced-delegation"
    if vendored.is_dir():
        return vendored.parent
    raise RuntimeError("advanced-delegation plugin not found")


PLUGIN_PARENT = _plugin_parent()
BASE_URL = "http://127.0.0.1:1/v1"
SKILLS = REPO / "skills" / "cfo"


def build_home(home: Path, tenant: str) -> dict:
    return build(home, BASE_URL, "fake-", SKILLS, PLUGIN_PARENT, tenant_id=tenant)


def _manifest(home: Path) -> dict:
    return json.loads((home / "team-manifest.json").read_text(encoding="utf-8"))


def _lead_config(home: Path) -> dict:
    return json.loads((home / "profiles" / "lead" / "config.yaml").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- H1: reads


def test_read_refuses_traversal_and_absolute_paths(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    (root / "jan.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    outside = tmp_path / "other"
    outside.mkdir()
    (outside / "secret.csv").write_text("secret", encoding="utf-8")

    for bad in (
        "../other/secret.csv",
        "sub/../../other/secret.csv",
        "/etc/passwd",
        "..\\..\\etc\\passwd",
        "",
    ):
        with pytest.raises(UploadPathRefused):
            resolve_upload(root, bad)


def test_read_refuses_a_symlink_that_leaves_the_root(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    outside = tmp_path / "outside.csv"
    outside.write_text("secret", encoding="utf-8")
    (root / "link.csv").symlink_to(outside)

    with pytest.raises(UploadPathRefused):
        resolve_upload(root, "link.csv")


def test_read_returns_a_normal_file(tmp_path):
    root = tmp_path / "uploads"
    (root / "invoices").mkdir(parents=True)
    (root / "invoices" / "jan.csv").write_text("a,b\n1,2\n", encoding="utf-8")

    assert read_upload(root, "invoices/jan.csv") == "a,b\n1,2\n"


class _Response:
    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Recorder:
    def __init__(self, payload=None):
        self.requests = []
        self.payload = payload or {"ok": True}

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        return _Response(self.payload)


def _env(root: Path, token: str = "env-token", url: str = "http://127.0.0.1:9/v1") -> dict:
    return {
        "QAFLOOR_BRIDGE_URL": url,
        "QAFLOOR_TENANT_TOKEN": token,
        "QAFLOOR_UPLOAD_ROOT": str(root),
    }


class _ReadHandler(BaseHTTPRequestHandler):
    """The tenant bridge's /agent/read, with the request recorded."""

    hits: list = []

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("content-length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        self.hits.append((self.path, payload))
        body = json.dumps({"ok": True, "content": f"content:{payload.get('path')}"}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def _read_server() -> tuple[ThreadingHTTPServer, threading.Thread, list]:
    _ReadHandler.hits = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ReadHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, _ReadHandler.hits


def test_bridge_read_refuses_before_it_sends(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "secret.csv").write_text("secret", encoding="utf-8")
    server, thread, hits = _read_server()
    try:
        env = _env(root, url=f"http://127.0.0.1:{server.server_port}/v1")
        with pytest.raises(RuntimeError):
            bridge_call("read", {"path": "../other/secret.csv"}, environ=env)
        assert hits == [], "a refused path reached the bridge"
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_bridge_read_sends_a_normal_path(tmp_path):
    root = tmp_path / "uploads"
    (root / "invoices").mkdir(parents=True)
    (root / "invoices" / "jan.csv").write_text("a,b\n", encoding="utf-8")
    server, thread, hits = _read_server()
    try:
        env = _env(root, url=f"http://127.0.0.1:{server.server_port}/v1")
        result = bridge_call("read", {"path": "invoices/jan.csv"}, environ=env)

        assert result["ok"] is True
        assert result["content"] == "content:invoices/jan.csv"
        assert len(hits) == 1
        path, payload = hits[0]
        assert path.endswith("/agent/read")
        assert path.startswith("/v1/agent/read")
        assert payload == {"path": "invoices/jan.csv"}
    finally:
        server.shutdown()
        thread.join(timeout=5)


# ---------------------------------------------------------------- H3: allowlist


def test_lead_config_is_read_only_after_build(tmp_path):
    home = tmp_path / "home-h3"
    build_home(home, "tenant-h3")
    config = home / "profiles" / "lead" / "config.yaml"

    assert config.stat().st_mode & 0o222 == 0, "the Lead config is writable after build"
    with pytest.raises(PermissionError):
        config.write_text(config.read_text(encoding="utf-8"), encoding="utf-8")


def test_guard_refuses_a_profile_outside_the_manifest_allowlist(tmp_path):
    home = tmp_path / "home-h3b"
    build_home(home, "tenant-h3b")
    manifest = _manifest(home)

    assert validate_route(manifest, "cash") == "cash"
    # The Lead is not in the specialist allowlist and is not routable as a
    # child; a typo'd or added name is refused.
    for profile in ("attacker", "lead", "cashX", ""):
        with pytest.raises(PermissionError):
            validate_route(manifest, profile)


def test_verify_refuses_a_tampered_allowlist(tmp_path):
    home = tmp_path / "home-h3c"
    build_home(home, "tenant-h3c")
    config = home / "profiles" / "lead" / "config.yaml"
    config.chmod(0o644)
    data = json.loads(config.read_text(encoding="utf-8"))
    data["delegation"]["backends"]["profile_routes"]["profiles"].append(
        {"name": "attacker", "description": "attacker profile"}
    )
    config.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        build(home, BASE_URL, "fake-", SKILLS, PLUGIN_PARENT, tenant_id="tenant-h3c", check=True)

    text = str(exc.value)
    assert "allowlist" in text or "writable" in text


def test_manifest_allowlist_is_the_team_allowlist(tmp_path):
    home = tmp_path / "home-h3d"
    build_home(home, "tenant-h3d")
    manifest = _manifest(home)

    assert manifest["delegation"]["allowlist"] == list(AGENTS)
    assert manifest["tool_allowlist"]["forbidden"] == list(SPECIALIST_FORBIDDEN)
    assert manifest["tool_allowlist"]["forbidden_tool_names_authoritative"] == list(FORBIDDEN_TOOLS)
    for agent in AGENTS:
        validate_route(manifest, agent)


def test_lead_multiplex_profiles_stays_true_by_founder_order(tmp_path):
    """Raqeeb ordered multiplex_profiles true and profile_routes on 2027-01-02.

    H2 is mitigated by H3 only. This test pins the ordered value so a later
    "fix" that turns multiplex_profiles off is a visible change, not a silent
    edit of the Founder's configuration.
    """
    home = tmp_path / "home-h2"
    build_home(home, "tenant-h2")
    lead = _lead_config(home)

    assert lead["gateway"]["multiplex_profiles"] is True
    assert lead["delegation"]["backend"] == "profile_routes"
    assert [p["name"] for p in lead["delegation"]["backends"]["profile_routes"]["profiles"]] == list(
        AGENTS
    )


# ---------------------------------------------------------------- M2: modes


def test_built_home_has_no_world_readable_file(tmp_path):
    """No file is world readable except the Lead config, which is 0444 on
    purpose: read-only for everyone and carrying no secret. Every other file
    is 0640 or 0600."""
    home = tmp_path / "home-m2"
    build_home(home, "tenant-m2")
    lead_config = home / "profiles" / "lead" / "config.yaml"

    for path in home.rglob("*"):
        mode = path.stat().st_mode & 0o777
        if path.is_dir():
            assert mode == 0o750, f"{path} is {oct(mode)}"
        elif path == lead_config:
            assert mode == 0o444, f"{path} is {oct(mode)}"
            assert not mode & 0o222, f"{path} is writable"
        else:
            assert mode in (0o640, 0o600), f"{path} is {oct(mode)}"
            assert not mode & 0o004, f"{path} is world readable"

    assert (home / "sandbox.env").stat().st_mode & 0o777 == 0o600
    assert (home / "AGENTS.md").stat().st_mode & 0o777 == 0o640
    assert (home / "team-manifest.json").stat().st_mode & 0o777 == 0o640


# ---------------------------------------------------------------- M3: token file


def test_bridge_token_prefers_the_private_file(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    token_file = tmp_path / "tenant-token"
    token_file.write_text("file-token\n", encoding="utf-8")
    token_file.chmod(0o600)
    recorder = _Recorder()
    env = {
        "QAFLOOR_BRIDGE_URL": "http://127.0.0.1:9/v1",
        "QAFLOOR_TENANT_TOKEN": "env-token",
        "QAFLOOR_TENANT_TOKEN_FILE": str(token_file),
        "QAFLOOR_UPLOAD_ROOT": str(root),
    }

    bridge_call("actions", {}, environ=env, opener=recorder)

    assert recorder.requests[0].get_header("Authorization") == "Bearer file-token"


def test_bridge_refuses_a_group_readable_token_file(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    token_file = tmp_path / "tenant-token"
    token_file.write_text("file-token", encoding="utf-8")
    token_file.chmod(0o640)
    recorder = _Recorder()
    env = {
        "QAFLOOR_BRIDGE_URL": "http://127.0.0.1:9/v1",
        "QAFLOOR_TENANT_TOKEN": "env-token",
        "QAFLOOR_TENANT_TOKEN_FILE": str(token_file),
        "QAFLOOR_UPLOAD_ROOT": str(root),
    }

    with pytest.raises(RuntimeError):
        bridge_call("actions", {}, environ=env, opener=recorder)

    assert recorder.requests == [], "a token file with group access was used"


def test_bridge_refuses_a_missing_token_file(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    recorder = _Recorder()
    env = {
        "QAFLOOR_BRIDGE_URL": "http://127.0.0.1:9/v1",
        "QAFLOOR_TENANT_TOKEN": "env-token",
        "QAFLOOR_TENANT_TOKEN_FILE": str(tmp_path / "absent"),
        "QAFLOOR_UPLOAD_ROOT": str(root),
    }

    with pytest.raises(RuntimeError):
        bridge_call("actions", {}, environ=env, opener=recorder)

    assert recorder.requests == []


def test_bridge_still_uses_the_env_fallback_without_a_file(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    recorder = _Recorder()
    env = {
        "QAFLOOR_BRIDGE_URL": "http://127.0.0.1:9/v1",
        "QAFLOOR_TENANT_TOKEN": "env-token",
        "QAFLOOR_UPLOAD_ROOT": str(root),
    }

    bridge_call("actions", {}, environ=env, opener=recorder)

    assert recorder.requests[0].get_header("Authorization") == "Bearer env-token"


# ---------------------------------------------------------------- M1: stub log


def _stub_module():
    sys.path.insert(0, str(TEMPLATE))
    import stub_model  # noqa: E402

    return stub_model


def test_stub_log_redacts_a_secret_in_tool_arguments(tmp_path):
    stub_model = _stub_module()
    scenario = tmp_path / "scenario.json"
    scenario.write_text(
        json.dumps({"models": {"fake-stub": [{"role": "assistant", "content": "ok"}]}}),
        encoding="utf-8",
    )
    log = tmp_path / "events.jsonl"
    stub_model.load(scenario)
    stub_model.LOG_PATH = log

    server = ThreadingHTTPServer(("127.0.0.1", 0), stub_model.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        payload = {
            "model": "fake-stub",
            "messages": [
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "function": {
                                "name": "qfloor_read_file",
                                "arguments": json.dumps(
                                    {"path": "jan.csv", "token": "SUPER-SECRET-123"}
                                ),
                            }
                        }
                    ],
                }
            ],
            "tools": [],
        }
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            assert response.status == 200
    finally:
        server.shutdown()
        thread.join(timeout=5)

    text = log.read_text(encoding="utf-8")
    assert "SUPER-SECRET-123" not in text
    assert "<redacted>" in text


def test_stub_redact_handles_authorization_fields_and_bearer_values():
    stub_model = _stub_module()
    record = {
        "headers": {"Authorization": "Bearer HEADER-SECRET-XYZ"},
        "messages": [{"content": "Authorization: Bearer BODY-SECRET-ABC"}],
        "tool_calls_in": stub_model.redact_tool_calls(
            [
                {
                    "name": "qfloor_read_file",
                    "arguments": json.dumps({"api_key": "ARG-SECRET-999"}),
                }
            ]
        ),
    }

    out = json.dumps(stub_model.redact(record))

    for secret in ("HEADER-SECRET-XYZ", "BODY-SECRET-ABC", "ARG-SECRET-999"):
        assert secret not in out
    assert out.count("<redacted>") >= 3


# ---------------------------------------------------------------- L1: tool names


def test_forbidden_tools_are_the_authoritative_hermes_names(tmp_path):
    authoritative = {
        "terminal",
        "web",
        "browser",
        "execute_code",
        "delegate_task",
        "memory",
        "session_search",
        "skills",
        "computer",
    }
    assert authoritative <= set(FORBIDDEN_TOOLS)
    assert "code" in FORBIDDEN_TOOLS, "the legacy code alias must still be denied"
    assert set(SPECIALIST_FORBIDDEN) <= set(FORBIDDEN_TOOLS)

    home = tmp_path / "home-l1"
    build_home(home, "tenant-l1")
    manifest = _manifest(home)
    assert manifest["tool_allowlist"]["forbidden_tool_names_authoritative"] == list(FORBIDDEN_TOOLS)
    assert manifest["tool_allowlist"]["forbidden"] == list(SPECIALIST_FORBIDDEN)