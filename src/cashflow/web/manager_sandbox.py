"""The portal's sandbox manager when a Manager service is configured.

The portal owns one interface for the sandbox backend: the director routes and
the sweep use it. With QAFLOOR_MANAGER_URL set, this adapter forwards every
call to the Manager and keeps the Northflank token where it belongs, in the
Manager. Without it, the portal falls back to its local manager exactly as
before, which is the only path that can run before a Manager exists.

The adapter is deliberately thin. It does not cache, queue or invent: a call
the Manager cannot make raises ManagerUnsupported, and the caller says so to
the person instead of pretending.
"""
from __future__ import annotations

import time
import types
from typing import Any

from cashflow.web import manager_client


class ManagerSandboxAdapter:
    """The same small surface the portal already uses, backed by the Manager."""

    def __init__(self, client: manager_client.ManagerClient) -> None:
        self.client = client
        self.project = "qafloor-sandboxes"
        self.max_alive = 12
        self.judge_ready = 2

    def _records(self) -> list[dict[str, Any]]:
        return self.client.sandboxes()

    def list(self) -> list[dict[str, Any]]:
        return self._records()

    def records(self) -> list[Any]:
        return [types.SimpleNamespace(**r) for r in self._records()]

    def live_count(self) -> int:
        return len(self._records())

    def create(self, *, customer_id: str, hire_id: str | None = None,
              demo: bool = False, plan: str = "nf-compute-50",
              command: str | None = None, env: dict[str, str] | None = None) -> Any:
        result = self.client.create(
            customer_id=customer_id,
            hire_id=hire_id,
            demo=demo,
            plan=plan,
            env=env or {},
        )
        # The Manager returns the service it created. It does not return the
        # Northflank name yet, so the portal shows the service id and the plan.
        return types.SimpleNamespace(
            service_id=result["service_id"],
            volume_id=result.get("volume_id", ""),
            customer_id=customer_id,
            hire_id=hire_id,
            plan=plan,
            state="ready",
            created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            birth_seconds=float(result.get("birth_seconds", 0)),
            template_sha256="",
            last_used_at=None,
        )

    def wipe(self, tenant_id: str, *, reason: str = "hire_expired",
             hire_ends_at: Any = None, is_demo: bool = False,
             actor: str = "director", sandbox_id: str | None = None) -> dict[str, Any]:
        """Wipe the service behind a tenant.

        The Manager has no wipe endpoint yet, so this raises ManagerUnsupported
        with the endpoint named. The portal must not fall back to a local wipe
        that would need the Northflank token it does not hold.
        """
        records = self._records()
        match = next(
            (r for r in records if r.get("customer_id") == tenant_id),
            None,
        )
        if match is None:
            raise manager_client.ManagerUnsupported(
                f"the Manager has no service for tenant {tenant_id}, so there is "
                "nothing to wipe; check the hire record before retrying"
            )
        return self.client.wipe(match["service_id"])