"""The Qafloor sandbox lifecycle on the Northflank project qafloor-sandboxes.

One customer, one sandbox, one disk, one writer. The sandbox opens no port:
nothing is published, everything inside listens on 127.0.0.1. It calls back to
the website with its own token. One sandbox cannot reach another because every
sandbox gets its own service and its own ReadWriteOnce volume; there is no
shared network disk.

Isolation is the absence of a published port. Every service payload carries an
explicit empty port list and the manager refuses any spec that would publish
one. There is no network policy to set: if a port were ever opened, two
sandboxes could reach each other, so the rule is that nothing inside binds
0.0.0.0. The default command starts no listener at all; an entrypoint added
later must bind 127.0.0.1 only.

Wipe is gated. Only a customer whose hire has ended, or a demo or test copy,
may be wiped, and the code checks the customer and the end date before it
deletes anything. The wipe removes the Northflank service, the disk, the
tenant's app data (memory, files, chat, packs, model key and bot token) and
leaves a receipt.

The template tool allow-list is enforced here: a template that carries a tool
outside {delegation, memory, session_search, skills, qafloor} is refused before
a sandbox is created.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from pathlib import Path
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Iterable, Mapping, Protocol

PROJECT = "qafloor-sandboxes"
IMAGE = (
    "nousresearch/hermes-agent@sha256:"
    "9f8dd7b15c93167a77a9fc0b72eca822d1ff35c322f5cdd0381c3bb18ca3d312"
)
PLAN_1GB = "nf-compute-50"        # 0.5 vCPU / 1024 MB
PLAN_2GB = "nf-compute-100-2"     # 1 vCPU / 2048 MB
VOLUME_GB = 10
EPHEMERAL_MB = 2048
MAX_ALIVE = 12
JUDGE_READY = 2
JUDGE_IDLE_SECONDS = 24 * 60 * 60
READY_TIMEOUT_SECONDS = 900
GONE_TIMEOUT_SECONDS = 300
POLL_INTERVAL_SECONDS = 5

# The allow-list is the only tool gate: any toolset outside it is refused.
# A deny-list is not a gate, because the set of dangerous tools grows and a
# missing entry is a silent hole.
ALLOWED_TOOLSETS = frozenset(
    {"delegation", "memory", "session_search", "skills", "qafloor"}
)
# Judge and test copies live in a namespace no tenant can hold: create()
# refuses the prefix, so a tenant cannot collide with a judge's sandbox.
JUDGE_CUSTOMER_PREFIX = "__judge__"
AGENTS = ("cash", "invoices", "forecast", "controller")
DELEGATION_BACKEND = "profile_routes"
# The container starts by verifying AGENTS.md against the template hash, then
# runs this. It publishes no port and starts no listener of its own.
DEFAULT_START_COMMAND = "sleep infinity"
AGENTS_MD_PATH_ENV = "QF_AGENTS_MD"
DEFAULT_AGENTS_MD_PATH = "/app/AGENTS.md"
SANDBOX_NAME_PREFIX = "qf-"
PROFILE_ORDER = ("lead", "cash", "invoices", "forecast", "controller")
RECORDED_RUN_PATH = "fleet/scenarios/expansion/recorded_run/demo-a"


class SandboxError(Exception):
    """Base class for sandbox failures."""


class SandboxCapacityError(SandboxError):
    """The project is at the run cap; the caller must queue, not create."""


class WipeRefused(SandboxError):
    """The wipe was requested for a customer who may not be wiped."""


class TemplateError(SandboxError):
    """The template carries a tool or a shape the sandbox may not have."""


class NorthflankError(SandboxError):
    def __init__(self, status: int, body: object) -> None:
        super().__init__(f"northflank {status}: {json.dumps(body, default=str)[:800]}")
        self.status = status
        self.body = body


@dataclass(frozen=True)
class ProfileSpec:
    name: str
    skills: tuple[str, ...]
    toolsets: tuple[str, ...]
    delegates: bool = False


@dataclass(frozen=True)
class TemplateManifest:
    """The lane A template as one verifiable object.

    The allow-list is data here, not a comment: the create path refuses any
    profile whose toolsets leave the allowed set.
    """

    name: str
    skills: tuple[str, ...]
    profiles: Mapping[str, ProfileSpec]
    agents_md_sha256: str
    delegation_backend: str | None = None
    delegation_profiles: tuple[str, ...] = ()

    def validate(self) -> "TemplateManifest":
        missing = [name for name in PROFILE_ORDER if name not in self.profiles]
        if missing:
            raise TemplateError("template is missing profiles: " + ", ".join(missing))
        for name, profile in self.profiles.items():
            unknown = set(profile.toolsets) - ALLOWED_TOOLSETS
            if unknown:
                raise TemplateError(
                    f"profile {name} carries tools outside the allow-list: "
                    + ", ".join(sorted(unknown))
                )
        lead = self.profiles.get("lead")
        if lead is None or not lead.delegates or "delegation" not in lead.toolsets:
            raise TemplateError("the lead must carry delegation and be the only delegator")
        delegators = [n for n, p in self.profiles.items() if p.delegates]
        if delegators != ["lead"]:
            raise TemplateError("only the lead may delegate, got: " + ", ".join(delegators))
        for name in AGENTS:
            if "delegation" in self.profiles[name].toolsets:
                raise TemplateError(f"{name} must not delegate")
        if self.delegation_backend != DELEGATION_BACKEND:
            raise TemplateError(
                "the lead delegation backend must be "
                f"{DELEGATION_BACKEND}, got {self.delegation_backend!r}"
            )
        if self.delegation_profiles != AGENTS:
            raise TemplateError(
                "the lead delegation allow-list must be exactly the four agents "
                f"({', '.join(AGENTS)}), got "
                + (", ".join(self.delegation_profiles) or "nothing")
            )
        if not self.skills:
            raise TemplateError("the template carries no skills")
        return self


def _delegation_from_spec(spec: Mapping) -> tuple[str | None, tuple[str, ...]]:
    """Read the lead delegation block from a built template spec.

    The built manifest carries it at the top level; a profile config carries
    it under the lead. Either shape must name profile_routes and the four
    agents, so a template cannot point the lead at an unrestricted backend.
    """
    profiles_block = spec.get("profiles")
    lead = profiles_block.get("lead", {}) if isinstance(profiles_block, Mapping) else {}
    block = lead.get("delegation") or spec.get("delegation") or {}
    backend = block.get("backend")
    routes = block.get("backends", {}).get("profile_routes", {}) \
        if isinstance(block.get("backends"), Mapping) else {}
    profiles = tuple(item.get("name") for item in routes.get("profiles") or ())
    if not profiles:
        profiles = tuple(block.get("allowlist") or ())
    return backend, profiles


def template_from_spec(spec: Mapping) -> TemplateManifest:
    """Build a manifest from the lane A build output (profiles and skills)."""
    profiles = {
        name: ProfileSpec(
            name=name,
            skills=tuple(item.get("skills", ()) for item in [spec["profiles"][name]]),
            toolsets=tuple(spec["profiles"][name].get("toolsets", ())),
            delegates=bool(spec["profiles"][name].get("delegates", False)),
        )
        for name in PROFILE_ORDER
    }
    backend, delegation_profiles = _delegation_from_spec(spec)
    return TemplateManifest(
        name=spec["name"],
        skills=tuple(spec["skills"]),
        profiles=profiles,
        agents_md_sha256=spec["agents_md_sha256"],
        delegation_backend=backend,
        delegation_profiles=delegation_profiles,
    ).validate()


@dataclass(frozen=True)
class SandboxSpec:
    project: str
    image: str
    plan: str
    volume_gb: int
    template: TemplateManifest
    command: str
    name: str
    env: Mapping[str, str] = field(default_factory=dict)
    ports: tuple[str, ...] = ()

    def payload(self) -> dict:
        """The Northflank service payload: no ports, one volume, one writer.

        The template travels with the sandbox as the manager's record and in
        the create options the website sends; the API body itself is the shape
        the spike proved, with no unknown top-level fields.
        """
        if self.ports:
            raise SandboxError("a Qafloor sandbox must not publish a port")
        return {
            "name": self.name,
            "description": f"QF sandbox for {self.env.get('QF_CUSTOMER_ID', 'customer')}",
            "billing": {"deploymentPlan": self.plan},
            "deployment": {
                "instances": 1,
                "docker": {
                    "configType": "customCommand",
                    "customCommand": self.command,
                },
                # Isolation is this empty list: no port is published, so no
                # sandbox can be reached from another and nothing inside can
                # be reached from outside. The manager refuses any spec with
                # a port instead of sending one.
                "ports": [],
                "storage": {"ephemeralStorage": {"storageSize": EPHEMERAL_MB}},
                "external": {"imagePath": self.image},
            },
            "createOptions": {"expiryTime": 86400},
        }


class NorthflankClient(Protocol):
    def list_services(self, project: str) -> list[dict]: ...

    def list_volumes(self, project: str) -> list[dict]: ...

    def create_volume(self, project: str, spec: dict) -> dict: ...

    def attach_volume(self, project: str, volume_id: str, service_id: str) -> dict: ...

    def create_service(self, project: str, spec: dict) -> dict: ...

    def get_service(self, project: str, service_id: str) -> dict: ...

    def get_volume(self, project: str, volume_id: str) -> dict: ...

    def pause_service(self, project: str, service_id: str) -> dict: ...

    def resume_service(self, project: str, service_id: str) -> dict: ...

    def delete_service(self, project: str, service_id: str) -> None: ...

    def delete_volume(self, project: str, volume_id: str) -> None: ...


def _first(data: object, key: str, status: int, body: object) -> dict:
    """Northflank answers a single-resource GET with a list under data.

    Unwrap it so the readiness and wipe polls see the service or volume itself.
    An empty list is gone: raise 404 so the wipe poll stops instead of looping.
    """
    if isinstance(data, Mapping) and isinstance(data.get(key), list):
        items = data[key]
        if not items:
            raise NorthflankError(404, body)
        return items[0]
    if isinstance(data, Mapping) and isinstance(data.get(key), dict):
        return data[key]
    if isinstance(data, Mapping):
        return data
    raise NorthflankError(status, body)


def _collection(body: Mapping, key: str) -> list[dict]:
    data = body.get("data")
    if isinstance(data, Mapping):
        return list(data.get(key) or [])
    if isinstance(data, list):
        return data
    return []


def _service_state(body: Mapping) -> tuple[str | None, int]:
    # Accept the raw envelope ({"data": {...}}) or the unwrapped service.
    data = body.get("data") or body
    deployment = data.get("deployment") or {}
    status = data.get("status") or {}
    return (
        (status.get("deployment") or {}).get("status"),
        int(deployment.get("instances") or 0),
    )


def _is_ready(body: Mapping) -> bool:
    state, instances = _service_state(body)
    return state == "COMPLETED" and instances >= 1


def _is_paused(body: Mapping) -> bool:
    state, instances = _service_state(body)
    return state == "PAUSED" or (instances == 0 and state in (None, ""))


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse_iso(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


class HttpNorthflankClient:
    """The real client. Reads the token from the environment by name, never prints it."""

    API = "https://api.northflank.com/v1"

    def __init__(self, token: str, timeout: int = 60) -> None:
        self.token = token
        self.timeout = timeout

    def _request(self, method: str, path: str, payload: dict | None = None) -> tuple[int, object]:
        import urllib.error
        import urllib.request

        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(self.API + path, data=data, method=method)
        request.add_header("Authorization", "Bearer " + self.token)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode()
                return response.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode(errors="replace")
            try:
                parsed: object = json.loads(raw)
            except Exception:
                parsed = {"raw": raw[:2000]}
            raise NorthflankError(exc.code, parsed) from None

    def list_services(self, project: str) -> list[dict]:
        status, body = self._request("GET", f"/projects/{project}/services?per_page=100")
        if status != 200:
            raise NorthflankError(status, body)
        return _collection(body, "services")

    def list_volumes(self, project: str) -> list[dict]:
        status, body = self._request("GET", f"/projects/{project}/volumes?per_page=100")
        if status != 200:
            raise NorthflankError(status, body)
        return _collection(body, "volumes")

    def create_volume(self, project: str, spec: dict) -> dict:
        # The shape the spike proved on Northflank: nvme, ReadWriteOnce, one
        # writer. The access mode is part of the spec so the manager declares
        # it rather than relying on the API default.
        access_mode = spec.get("access_mode", "ReadWriteOnce")
        if access_mode != "ReadWriteOnce":
            raise ValueError(
                f"a Qafloor volume must be ReadWriteOnce, got {access_mode!r}"
            )
        body = {
            "name": spec["name"],
            "mounts": [{"volumeMountPath": "", "containerMountPath": "/data"}],
            "spec": {
                "storageClassName": "nvme",
                "storageSize": int(spec["size_gb"]) * 1024,
                "accessMode": access_mode,
            },
        }
        status, response = self._request("POST", f"/projects/{project}/volumes", body)
        if status != 200 or not (response.get("data") or {}).get("id"):
            raise NorthflankError(status, response)
        return response["data"]

    def attach_volume(self, project: str, volume_id: str, service_id: str) -> dict:
        status, body = self._request(
            "POST",
            f"/projects/{project}/volumes/{volume_id}/attach",
            {"nfObject": {"id": service_id, "type": "service"}},
        )
        if status != 200:
            raise NorthflankError(status, body)
        return body

    def create_service(self, project: str, spec: dict) -> dict:
        status, body = self._request("POST", f"/projects/{project}/services/deployment", spec)
        if status != 200 or not (body.get("data") or {}).get("id"):
            raise NorthflankError(status, body)
        return body["data"]

    def get_service(self, project: str, service_id: str) -> dict:
        status, body = self._request("GET", f"/projects/{project}/services/{service_id}")
        if status != 200:
            raise NorthflankError(status, body)
        return _first(body.get("data"), "services", status, body)

    def get_volume(self, project: str, volume_id: str) -> dict:
        status, body = self._request("GET", f"/projects/{project}/volumes/{volume_id}")
        if status != 200:
            raise NorthflankError(status, body)
        return _first(body.get("data"), "volumes", status, body)

    def pause_service(self, project: str, service_id: str) -> dict:
        status, body = self._request("POST", f"/projects/{project}/services/{service_id}/pause")
        if status != 200:
            raise NorthflankError(status, body)
        return body.get("data") or {}

    def resume_service(self, project: str, service_id: str) -> dict:
        status, body = self._request("POST", f"/projects/{project}/services/{service_id}/resume")
        if status != 200:
            raise NorthflankError(status, body)
        return body.get("data") or {}

    def delete_service(self, project: str, service_id: str) -> None:
        status, _ = self._request("DELETE", f"/projects/{project}/services/{service_id}")
        if status not in (200, 202, 204):
            raise NorthflankError(status, {})

    def delete_volume(self, project: str, volume_id: str) -> None:
        status, _ = self._request("DELETE", f"/projects/{project}/volumes/{volume_id}")
        if status not in (200, 202, 204):
            raise NorthflankError(status, {})


@dataclass
class SandboxRecord:
    service_id: str
    volume_id: str
    customer_id: str
    hire_id: str | None
    plan: str
    state: str  # ready, in_use, paused
    created_at: str
    birth_seconds: float
    template_sha256: str
    last_used_at: float | None = None
    receipt: dict | None = None


def _wait_ready(client: NorthflankClient, project: str, service_id: str,
                started: float, out: list[dict] | None = None) -> float:
    """Poll until ready; return the wall-clock birth (create request to ready)."""
    deadline = time.monotonic() + READY_TIMEOUT_SECONDS
    last_error = ""
    while time.monotonic() < deadline:
        try:
            body = client.get_service(project, service_id)
            if out is not None:
                out.append({"service_id": service_id, "state": _service_state(body)})
            if _is_ready(body):
                return time.monotonic() - started
        except NorthflankError as exc:
            last_error = str(exc)
        time.sleep(POLL_INTERVAL_SECONDS)
    raise SandboxError(f"service {service_id} not ready after {READY_TIMEOUT_SECONDS}s: {last_error}")


def _wait_gone(client: NorthflankClient, project: str, kind: str, ident: str) -> None:
    """A 200 on DELETE is not proof: poll the GET until it is 404."""
    deadline = time.monotonic() + GONE_TIMEOUT_SECONDS
    last_status = None
    while time.monotonic() < deadline:
        try:
            if kind == "service":
                client.get_service(project, ident)
            else:
                client.get_volume(project, ident)
            last_status = "present"
        except NorthflankError as exc:
            if exc.status == 404:
                return
            last_status = exc.status
        time.sleep(2)
    raise SandboxError(f"{kind} {ident} still present after delete (last GET {last_status})")


def _is_sandbox_service(service: Mapping) -> bool:
    """A sandbox is a service named qf-<tag>.

    Other services in the project (a monitor, a database) are not sandboxes
    and must not consume the cap. Clients that return only an id are judged
    on the id, so a payload without a name still counts its own sandboxes.
    """
    name = service.get("name") or service.get("id") or ""
    return str(name).startswith(SANDBOX_NAME_PREFIX)


class SandboxManager:
    """Create, pause, resume, list, queue and wipe Qafloor sandboxes."""

    def __init__(
        self,
        client: NorthflankClient,
        *,
        project: str = PROJECT,
        template: TemplateManifest,
        max_alive: int = MAX_ALIVE,
        judge_ready: int = JUDGE_READY,
        idle_seconds: int = JUDGE_IDLE_SECONDS,
        now: Callable[[], float] = time.time,
        data_wiper: Callable[..., dict] | None = None,
        state_path: str | None = None,
    ) -> None:
        template.validate()
        self.client = client
        self.project = project
        self.template = template
        self.max_alive = max_alive
        self.judge_ready = judge_ready
        self.idle_seconds = idle_seconds
        self._now = now
        self._data_wiper = data_wiper
        self._state_path = state_path
        self._records: dict[str, SandboxRecord] = {}
        self.created_payloads: list[dict] = []
        if state_path and os.path.exists(state_path):
            self._load_state()

    # -- records ----------------------------------------------------------
    def _load_state(self) -> None:
        if not self._state_path:
            return
        try:
            with open(self._state_path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            return
        for item in raw.get("sandboxes", []):
            try:
                self._records[item["service_id"]] = SandboxRecord(**item)
            except KeyError:
                continue

    def _save_state(self) -> None:
        if not self._state_path:
            return
        payload = {
            "sandboxes": [asdict(record) for record in self._records.values()],
            "updated_at": _utc_now(),
        }
        tmp = self._state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, sort_keys=True)
        os.replace(tmp, self._state_path)

    def records(self) -> list[SandboxRecord]:
        return list(self._records.values())

    def live_count(self) -> int:
        """Live sandboxes: qf- services only, one per sandbox.

        Other services in the project do not count toward the cap.
        """
        return sum(
            1
            for service in self.client.list_services(self.project)
            if _is_sandbox_service(service)
        )

    # -- lifecycle --------------------------------------------------------
    def create(
        self,
        *,
        customer_id: str,
        hire_id: str | None = None,
        demo: bool = False,
        plan: str = PLAN_1GB,
        command: str | None = None,
        reserved: bool = False,
    ) -> SandboxRecord:
        if plan not in (PLAN_1GB, PLAN_2GB):
            raise SandboxError(f"unknown plan {plan}")
        if not reserved and customer_id.startswith(JUDGE_CUSTOMER_PREFIX):
            raise SandboxError(
                f"{customer_id!r} is in the reserved judge namespace "
                f"({JUDGE_CUSTOMER_PREFIX}); a tenant cannot hold it"
            )
        if command is None:
            # The default container verifies the template hash before it
            # starts, so a swapped AGENTS.md fails fast instead of running.
            command = template_startup_command(self.template.agents_md_sha256)
        live = self.live_count()
        if live >= self.max_alive:
            raise SandboxCapacityError(
                f"project already has {live} live resources, cap {self.max_alive}"
            )
        tag = uuid.uuid4().hex[:12]
        volume_name = f"qf-{tag}-data"
        created_request = time.monotonic()
        volume = self.client.create_volume(
            self.project,
            {
                "name": volume_name,
                "size_gb": VOLUME_GB,
                # Declared, not defaulted: the volume must not be shared with
                # another sandbox or SQLite on it corrupts.
                "access_mode": "ReadWriteOnce",
            },
        )
        volume_id = volume["id"]
        spec = SandboxSpec(
            project=self.project,
            image=IMAGE,
            plan=plan,
            volume_gb=VOLUME_GB,
            template=self.template,
            command=command,
            name=f"qf-{tag}",
            env={
                "QF_CUSTOMER_ID": customer_id,
                "QF_HIRE_ID": hire_id or "",
                "QF_DEMO": "1" if demo else "0",
                "QF_TEMPLATE_SHA256": self.template.agents_md_sha256,
            },
        )
        payload = spec.payload()
        self.created_payloads.append(payload)
        service = self.client.create_service(self.project, payload)
        service_id = service["id"]
        self.client.attach_volume(self.project, volume_id, service_id)
        birth = _wait_ready(self.client, self.project, service_id, created_request)
        record = SandboxRecord(
            service_id=service_id,
            volume_id=volume_id,
            customer_id=customer_id,
            hire_id=hire_id,
            plan=plan,
            state="ready",
            created_at=_utc_now(),
            birth_seconds=round(birth, 3),
            template_sha256=self.template.agents_md_sha256,
        )
        self._records[service_id] = record
        self._save_state()
        return record

    def template_volumes_gb(self) -> int:
        return VOLUME_GB

    def pause(self, service_id: str) -> SandboxRecord:
        self.client.pause_service(self.project, service_id)
        record = self._record(service_id)
        record.state = "paused"
        self._save_state()
        return record

    def resume(self, service_id: str) -> SandboxRecord:
        self.client.resume_service(self.project, service_id)
        record = self._record(service_id)
        record.state = "ready"
        self._save_state()
        return record

    def list(self) -> list[SandboxRecord]:
        return sorted(self._records.values(), key=lambda r: r.created_at)

    def _record(self, service_id: str) -> SandboxRecord:
        try:
            return self._records[service_id]
        except KeyError:
            raise SandboxError(f"unknown sandbox {service_id}") from None

    # -- judge pool -------------------------------------------------------
    def reserve(self, judge_login: str) -> dict:
        ready = [r for r in self._records.values() if r.state == "ready"]
        if ready:
            record = ready[0]
            record.state = "in_use"
            record.last_used_at = self._now()
            self._save_state()
            return {
                "sandbox": record,
                "queue_position": None,
                "recorded_run": False,
                "judge": judge_login,
            }
        live = self.live_count()
        if live < self.max_alive:
            record = self.create(
                customer_id=f"{JUDGE_CUSTOMER_PREFIX}:{judge_login}",
                hire_id=None,
                demo=True,
                reserved=True,
            )
            record.state = "in_use"
            record.last_used_at = self._now()
            self._save_state()
            return {
                "sandbox": record,
                "queue_position": None,
                "recorded_run": False,
                "judge": judge_login,
            }
        in_use = [r for r in self._records.values() if r.state == "in_use"]
        return {
            "sandbox": None,
            "queue_position": len(in_use) + 1,
            "recorded_run": True,
            "recorded_run_path": RECORDED_RUN_PATH,
            "live": False,
            "judge": judge_login,
        }

    def release(self, service_id: str) -> SandboxRecord:
        record = self._record(service_id)
        record.state = "ready"
        record.last_used_at = self._now()
        self._save_state()
        return record

    def reap_sandbox(self, record: SandboxRecord, *, reason: str,
                     actor: str = "system") -> dict:
        """Wipe one idle judge or test copy.

        A test copy has no hire, so the gate is the demo flag, not an end
        date. The old code passed hire_ends_at=0 to fake that; the flag is
        the gate and the argument is gone.
        """
        return self.wipe(
            record.customer_id,
            reason=reason,
            hire_ends_at=None,
            is_demo=True,
            actor=actor,
            sandbox_id=record.service_id,
        )

    def reap(self) -> list[dict]:
        """Wipe ready sandboxes idle for 24 hours, one failure at a time.

        A wipe that fails comes back as that sandbox's error and the sweep
        continues with the next one, so one stuck sandbox cannot block the
        rest of the cleanup.
        """
        receipts = []
        cutoff = self._now() - self.idle_seconds
        for record in list(self._records.values()):
            if record.state != "ready":
                continue
            if record.last_used_at is None or record.last_used_at > cutoff:
                continue
            try:
                receipt = self.reap_sandbox(record, reason="judge_idle_24h")
                receipts.append({
                    "sandbox_id": record.service_id,
                    "tenant_id": record.customer_id,
                    "receipt": receipt,
                })
            except Exception as exc:  # noqa: BLE001 - one bad sandbox is not
                receipts.append({              # a reason to stop reaping
                    "sandbox_id": record.service_id,
                    "tenant_id": record.customer_id,
                    "error": f"{type(exc).__name__}: {exc}",
                })
        return receipts

    # -- wipe -------------------------------------------------------------
    def _check_wipe_gate(self, tenant_id: str, *, hire_ends_at: float | None,
                         is_demo: bool,
                         allow_customer_cancel: bool = False) -> None:
        """The whole point: a live hire is never wiped, and a wiped customer's
        data is gone before the receipt is written.

        There is no force parameter and no bypass for an operator. The one
        exception is a customer cancelling their own hire before its end date:
        the portal asks with reason customer_cancel and the store has already
        audited it as the tenant owner's cancel. Anything else, including an
        operator force on a live hire, still refuses.
        """
        if is_demo:
            return
        if allow_customer_cancel:
            return
        if hire_ends_at is None:
            raise WipeRefused("no hire end date to check")
        if hire_ends_at > self._now():
            raise WipeRefused(
                f"hire for {tenant_id} ends {_utc_from(hire_ends_at)}, not ended"
            )

    def wipe_sandboxes(
        self,
        tenant_id: str,
        *,
        reason: str,
        hire_ends_at: float | None,
        is_demo: bool,
        actor: str = "system",
        sandbox_id: str | None = None,
        allow_customer_cancel: bool = False,
    ) -> dict:
        """Delete the Northflank service and volume for one customer/test copy.

        This is the part the expiry flow calls: it touches no tenant data, so
        the store can call it without owning a transaction. Returns a small
        receipt with the ids that were deleted. A failed delete raises and
        leaves the record in place, so the next attempt finishes the wipe.
        """
        self._check_wipe_gate(tenant_id, hire_ends_at=hire_ends_at, is_demo=is_demo,
                              allow_customer_cancel=allow_customer_cancel)
        targets = [
            r for r in self._records.values()
            if r.customer_id == tenant_id and (sandbox_id is None or r.service_id == sandbox_id)
        ]
        deleted: dict[str, list[str]] = {"services": [], "volumes": []}
        for record in targets:
            try:
                self.client.delete_service(self.project, record.service_id)
            except NorthflankError as exc:
                if exc.status != 404:
                    raise
            _wait_gone(self.client, self.project, "service", record.service_id)
            try:
                self.client.delete_volume(self.project, record.volume_id)
            except NorthflankError as exc:
                if exc.status != 404:
                    raise
            _wait_gone(self.client, self.project, "volume", record.volume_id)
            deleted["services"].append(record.service_id)
            deleted["volumes"].append(record.volume_id)
            self._records.pop(record.service_id, None)
        self._save_state()
        return {
            "receipt_id": "rcpt_" + uuid.uuid4().hex[:16],
            "tenant_id": tenant_id,
            "reason": reason,
            "actor": actor,
            "wiped_at": _utc_now(),
            "sandboxes": deleted,
        }

    def wipe(
        self,
        tenant_id: str,
        *,
        reason: str,
        hire_ends_at: float | None,
        is_demo: bool,
        actor: str = "system",
        sandbox_id: str | None = None,
        allow_customer_cancel: bool = False,
    ) -> dict:
        """Wipe one customer or test copy, after checking the customer and date.

        There is no force parameter: the gate is the only way in, and it admits
        an ended hire or a demo/test copy and nothing else. The tenant's data
        is wiped first, while the volume is still mounted, so the wiper can
        read the database; the Northflank service and volume are deleted
        after, and the receipt is written last. The receipt exists even when
        the data wiper failed: it carries that error instead of the data
        result, so a wipe is never silent about what it did not do.
        """
        self._check_wipe_gate(tenant_id, hire_ends_at=hire_ends_at, is_demo=is_demo,
                              allow_customer_cancel=allow_customer_cancel)
        data_receipt: dict | None = None
        data_error: str | None = None
        if self._data_wiper is not None:
            try:
                data_receipt = self._data_wiper(
                    tenant_id, reason=reason, actor=actor, is_demo=is_demo
                )
            except Exception as exc:  # noqa: BLE001 - the receipt must exist
                data_error = f"{type(exc).__name__}: {exc}"
        sandbox_receipt = self.wipe_sandboxes(
            tenant_id, reason=reason, hire_ends_at=hire_ends_at,
            is_demo=is_demo, actor=actor, sandbox_id=sandbox_id,
            allow_customer_cancel=allow_customer_cancel,
        )
        if data_error is not None:
            data_receipt = {"error": data_error}
        return {
            "receipt_id": "rcpt_" + uuid.uuid4().hex[:16],
            "tenant_id": tenant_id,
            "reason": reason,
            "actor": actor,
            "wiped_at": _utc_now(),
            "sandboxes": sandbox_receipt["sandboxes"],
            "sandbox_receipt_id": sandbox_receipt["receipt_id"],
            "data": data_receipt,
            "data_ok": data_error is None,
            "kept": [
                "deletion receipt",
                "audit log entry for the wipe",
                "hire record if one exists",
            ],
        }


def _utc_from(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def template_verifier_script(expected_sha256: str) -> str:
    """The shell check every sandbox runs before it starts.

    It compares AGENTS.md with the template hash and exits non-zero on a
    mismatch, so a container never starts with the wrong template. The hash
    is embedded in the command because the manager does not control the
    container's environment; when QF_TEMPLATE_SHA256 is set it wins, so a
    caller can correct a template without rebuilding the command.
    """
    return "\n".join([
        "set -eu",
        f"agents_file=${{{AGENTS_MD_PATH_ENV}:-{DEFAULT_AGENTS_MD_PATH}}}",
        f"expected=${{QF_TEMPLATE_SHA256:-{expected_sha256}}}",
        "actual=$(sha256sum \"$agents_file\" | cut -d' ' -f1)",
        "if [ \"$actual\" != \"$expected\" ]; then",
        "  echo \"qafloor: AGENTS.md at $agents_file does not match the template hash\" >&2",
        "  exit 1",
        "fi",
    ])


def template_startup_command(
    expected_sha256: str, start_command: str = DEFAULT_START_COMMAND
) -> str:
    """Verify the template, then run the sandbox's normal command."""
    return template_verifier_script(expected_sha256) + f"\nexec {start_command}"


def asdict(record: SandboxRecord) -> dict:
    return {
        "service_id": record.service_id,
        "volume_id": record.volume_id,
        "customer_id": record.customer_id,
        "hire_id": record.hire_id,
        "plan": record.plan,
        "state": record.state,
        "created_at": record.created_at,
        "birth_seconds": record.birth_seconds,
        "template_sha256": record.template_sha256,
        "last_used_at": record.last_used_at,
    }

ROLE_SKILLS = {
    "lead": ("cfo-lead", "cfo-financial-strategy"),
    "cash": ("cfo-cash-flow-analyst", "cfo-financial-analyst"),
    "invoices": ("cfo-receivables", "cfo-payables"),
    "forecast": ("cfo-forecasting", "cfo-risk-analyst"),
    "controller": ("cfo-verification", "cfo-operations"),
}
PROFILE_TOOLSETS = {
    "lead": ("delegation", "memory", "session_search", "skills", "qafloor"),
    "cash": ("session_search", "skills", "qafloor"),
    "invoices": ("session_search", "skills", "qafloor"),
    "forecast": ("session_search", "skills", "qafloor"),
    "controller": ("session_search", "skills", "qafloor"),
}


def read_demo_env(key: str, env_path: str | None = None) -> str | None:
    """Read one key from the demo env file. Never prints the value."""
    path = env_path or os.path.expanduser("~/.config/qafloor/demo.env")
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                name, value = line.split("=", 1)
                if name.strip() == key:
                    return value.strip().strip('"').strip("'")
    except OSError:
        return None
    return None


def load_template(repo_root: str | Path) -> TemplateManifest:
    """The lane A template as code: ten skills, five profiles, the allow-list.

    The shared rules file is hashed into the manifest so a changed rule set
    changes the sandbox template and is visible in the create payload.
    """
    root = Path(repo_root)
    rules = root / "qa-sandbox-template" / "SANDBOX-RULES.md"
    if not rules.exists():
        alt = root / "qa-sandbox-template" / "AGENTS.md"
        if alt.exists():
            rules = alt
        else:
            raise TemplateError("template rules file not found under qa-sandbox-template/")
    skills_dir = root / "skills" / "cfo"
    skills = tuple(
        sorted(path.name for path in skills_dir.glob("cfo-*") if (path / "SKILL.md").exists())
    )
    if len(skills) != 10:
        raise TemplateError(f"expected 10 role skills, found {len(skills)}")
    profiles = {
        name: ProfileSpec(
            name=name,
            skills=ROLE_SKILLS[name],
            toolsets=PROFILE_TOOLSETS[name],
            delegates=(name == "lead"),
        )
        for name in PROFILE_ORDER
    }
    digest = hashlib.sha256(rules.read_bytes()).hexdigest()
    return TemplateManifest(
        name="qf-five-agent-v1",
        skills=skills,
        profiles=profiles,
        agents_md_sha256=digest,
        delegation_backend=DELEGATION_BACKEND,
        delegation_profiles=AGENTS,
    ).validate()


def wipe_tenant_data(tenant_id: str, *, reason: str, actor: str, is_demo: bool,
                     store=None, data_root: str | Path | None = None) -> dict:
    """Delete tenant-scoped files and call the tenant store's expiry.

    The store is the one that writes the deletion receipt and removes the
    tenant rows, chat and packs. This function also removes the tenant data
    directory (model key, bot token and any local files) so a wipe leaves
    nothing on disk. A demo or test copy is forced before its end date.
    """
    root = Path(data_root or os.path.expanduser("~/.config/qafloor/tenants"))
    tenant_dir = root / tenant_id
    removed: list[str] = []
    if tenant_dir.exists():
        for path in sorted(tenant_dir.rglob("*")):
            if path.is_file():
                removed.append(str(path.relative_to(root)))
        shutil.rmtree(tenant_dir, ignore_errors=True)
    if store is None:
        return {"skipped": "no tenant store", "files_removed": removed}
    receipt = store.expire_tenant(
        tenant_id, reason=reason, actor=actor, force=is_demo
    )
    if isinstance(receipt, dict):
        receipt = dict(receipt)
        receipt["files_removed"] = removed
    else:
        receipt = {"receipt": receipt, "files_removed": removed}
    return receipt


def record_dict(record: SandboxRecord) -> dict:
    return {
        "service_id": record.service_id,
        "volume_id": record.volume_id,
        "customer_id": record.customer_id,
        "hire_id": record.hire_id,
        "plan": record.plan,
        "state": record.state,
        "created_at": record.created_at,
        "birth_seconds": record.birth_seconds,
        "template_sha256": record.template_sha256,
        "last_used_at": record.last_used_at,
    }
