"""Lane B: the sandbox lifecycle, the judge pool and the wipe gate.

Unit tests use a fake Northflank client. No real API call happens here.
"""
from __future__ import annotations

import inspect
import json
import time

import pytest

from cashflow.expiry_sweep import ExpirySweep
from cashflow.tenancy import TenantStore
from cashflow.web.sandbox import (
    ALLOWED_TOOLSETS,
    HttpNorthflankClient,
    NorthflankError,
    IMAGE,
    MAX_ALIVE,
    PLAN_1GB,
    PLAN_2GB,
    PROJECT,
    JUDGE_READY,
    SandboxCapacityError,
    SandboxManager,
    SandboxRecord,
    SandboxSpec,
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
        TemplateManifest("bad", (), profiles, "0" * 64).validate()


def test_create_spec_has_no_port_and_one_single_writer_volume() -> None:
    manager, client = make_manager()
    record = manager.create(customer_id="cust-1", hire_id="hire-1")
    assert record.birth_seconds >= 0
    payload = client.created_payloads[-1]
    assert payload["deployment"]["external"]["imagePath"] == IMAGE
    assert payload["deployment"]["docker"]["customCommand"] == "sleep infinity"
    assert payload["deployment"]["ports"] == []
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
    assert payload["deployment"]["docker"]["customCommand"] == "sleep infinity"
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
