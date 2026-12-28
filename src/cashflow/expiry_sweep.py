"""Automatic expiry sweep for Qafloor per-day hires.

A tenant who never opens /hire still loses their sandbox on the day their
hire ends. The web server runs this sweep in a background thread: one tick
records the day N-1 warning in the tenant audit and deletes every expired
hire, writing its deletion receipt.

The sweep is idempotent. A second tick with no state change warns nothing
and deletes nothing. A deletion that already happened returns the existing
receipt instead of writing a second one.

There is no notifier for hire warnings in the product, so the warning is
recorded in the tenant audit with the action ``hire.warning``. The hire page
still shows the same text to a tenant who visits during the last day.

Run
---
    python -m cashflow.web.app          starts the thread when the tenant
                                       DB is configured (QAFLOOR_SWEEP_SECONDS)
    python scripts/qafloor_hire.py expire-due   the manual/CLI equivalent
"""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass, field

from .tenancy import TenantStore

logger = logging.getLogger("qafloor.expiry_sweep")

DEFAULT_INTERVAL_SECONDS = 300.0
MIN_INTERVAL_SECONDS = 1.0


def interval_from_env(default: float = DEFAULT_INTERVAL_SECONDS) -> float:
    """Read QAFLOOR_SWEEP_SECONDS, falling back to the default.

    A missing, unparsable or non-positive value falls back to the default and
    is logged, so a bad setting never disables the sweep silently.
    """
    raw = os.environ.get("QAFLOOR_SWEEP_SECONDS")
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw)
    except ValueError:
        logger.warning("QAFLOOR_SWEEP_SECONDS=%r is not a number; using %ss",
                       raw, default)
        return default
    if value < MIN_INTERVAL_SECONDS:
        logger.warning("QAFLOOR_SWEEP_SECONDS=%r is too small; using %ss",
                       raw, default)
        return default
    return value


@dataclass
class SweepReport:
    """What one tick did. Empty lists mean nothing to do."""

    warned: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


class ExpirySweep:
    """One sweep tick, owned by a caller that supplies the store."""

    def __init__(self, store: TenantStore, *,
                 interval: float = DEFAULT_INTERVAL_SECONDS,
                 warn: bool = True) -> None:
        self.store = store
        self.interval = float(interval)
        self.warn = warn

    def tick(self) -> SweepReport:
        """Run one pass: warn due tenants, then delete expired ones.

        The warning runs first so a tenant who expires on the next tick still
        has their day N-1 notice recorded if the pass lands in the window.
        Deletion is the important half; a warning failure is recorded and the
        sweep continues.
        """
        report = SweepReport()
        if self.warn:
            try:
                report.warned = self.store.warn_due_tenants()
            except Exception as exc:  # noqa: BLE001
                # One bad tenant must not stop the sweep.
                report.errors.append(f"warning sweep: {type(exc).__name__}: {exc}")
        try:
            report.deleted = [
                row["tenant_id"] for row in self.store.expire_due_tenants()
            ]
        except Exception as exc:  # noqa: BLE001 - see above
            report.errors.append(f"deletion sweep: {type(exc).__name__}: {exc}")
        return report

    def run_forever(self, stop_event: threading.Event, *,
                    interval: float | None = None,
                    wait=None) -> None:
        """Tick until ``stop_event`` is set.

        ``wait`` is injectable for tests: it is called with the interval and
        returns True when the loop should stop. The default waits on the stop
        event, so a stop is immediate and there is no busy loop.
        """
        interval = self.interval if interval is None else float(interval)
        wait = wait or (lambda seconds: stop_event.wait(seconds))
        while not stop_event.is_set():
            report = self.tick()
            if report.errors:
                logger.error("qafloor sweep error: %s", "; ".join(report.errors))
            elif report.warned or report.deleted:
                logger.info("qafloor sweep: warned=%s deleted=%s",
                            len(report.warned), len(report.deleted))
            if wait(interval):
                break


def start_sweep_thread(store: TenantStore, interval: float | None = None, *,
                       stop_event: threading.Event | None = None,
                       wait=None, name: str = "qafloor-expiry-sweep"
                       ) -> tuple[threading.Thread, threading.Event]:
    """Start the sweep thread and return it with its stop event.

    The first tick runs immediately, so a restart catches up on anything that
    expired while the process was down. The thread is a daemon: it never
    keeps the portal alive after a shutdown.
    """
    sweep = ExpirySweep(store, interval=DEFAULT_INTERVAL_SECONDS
                        if interval is None else float(interval))
    stop = stop_event if stop_event is not None else threading.Event()
    thread = threading.Thread(
        target=sweep.run_forever,
        args=(stop,),
        kwargs={"interval": sweep.interval, "wait": wait},
        name=name,
        daemon=True,
    )
    thread.start()
    return thread, stop