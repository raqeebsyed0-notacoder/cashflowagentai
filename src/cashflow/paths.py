"""Storage roots for Qafloor.

The deployed app keeps its writable state on a volume. On the live host that
volume is mounted at /data; in the compose setup the volume is /app/data and
the source tree is read-only. This module is the single place that decides
where a default file lives, so a deploy never silently writes into the
read-only source tree and review decisions and the outbox default under /data
on the live host.

QAFLOOR_DATA_DIR overrides the root. Otherwise /data is used when it exists
and is writable by the running user; the repository's data/ directory is the
fallback for local runs and for the compose image, where /app/data is the
volume.
"""

from __future__ import annotations

import os
from pathlib import Path

# src/cashflow/paths.py -> cashflow -> src -> repository root
REPO_ROOT = Path(__file__).resolve().parent.parent.parent

_DATA_ROOT: Path | None = None


def data_root() -> Path:
    """Return the writable data root, decided once per process."""
    global _DATA_ROOT
    if _DATA_ROOT is not None:
        return _DATA_ROOT
    override = os.environ.get("QAFLOOR_DATA_DIR", "").strip()
    if override:
        _DATA_ROOT = Path(override).expanduser()
        return _DATA_ROOT
    candidate = Path("/data")
    if candidate.is_dir():
        try:
            probe = candidate / ".qafloor-write-test"
            probe.write_text("", encoding="utf-8")
            probe.unlink()
            _DATA_ROOT = candidate
            return _DATA_ROOT
        except OSError:
            pass
    _DATA_ROOT = REPO_ROOT / "data"
    return _DATA_ROOT


def review_store_file() -> Path:
    """The director decision record: <data root>/review-decisions.json."""
    override = os.environ.get("CASHFLOW_REVIEW_STORE", "").strip()
    if override:
        return Path(override).expanduser()
    return data_root() / "review-decisions.json"


def review_outbox_directory() -> Path:
    """Workflow execution records: <data root>/outbox."""
    override = os.environ.get("CASHFLOW_REVIEW_OUTBOX", "").strip()
    if override:
        return Path(override).expanduser()
    return data_root() / "outbox"


def notify_outbox_path() -> Path:
    """The dry-run mail outbox: <data root>/notify-outbox.jsonl."""
    override = os.environ.get("QAFLOOR_OUTBOX_FILE", "").strip()
    if override:
        return Path(override).expanduser()
    return data_root() / "notify-outbox.jsonl"


def audit_path() -> Path:
    """The append-only audit trail, honoring CASHFLOW_AUDIT_FILE."""
    override = os.environ.get("CASHFLOW_AUDIT_FILE", "").strip()
    if override:
        return Path(override).expanduser()
    return data_root() / "audit.jsonl"


def tenant_db_path() -> Path:
    """The tenant SQLite database, honoring QAFLOOR_TENANT_DB."""
    override = os.environ.get("QAFLOOR_TENANT_DB", "").strip()
    if override:
        return Path(override).expanduser()
    return data_root() / "tenants.db"


__all__ = [
    "REPO_ROOT",
    "audit_path",
    "data_root",
    "notify_outbox_path",
    "review_outbox_directory",
    "review_store_file",
    "tenant_db_path",
]