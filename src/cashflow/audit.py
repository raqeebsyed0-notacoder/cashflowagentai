"""Durable, append-only, tamper-evident audit trail for invoice decisions.

README line 62 promises the system records what was proposed, approved,
rejected and executed.  This module is the store that keeps that promise
across process restarts.

Mechanism (the append-only guarantee)
-------------------------------------
* One JSON object per line (JSONL), written with a file handle opened in
  append mode (``"a"``), flushed and ``os.fsync``-ed after every record.
  The module exposes **no** API that edits, rewrites or deletes a record.
* Every record carries ``seq`` (monotonic from 1), ``prev`` (the previous
  record's hash) and ``hash`` (:func:`hashlib.sha256` over ``prev`` plus the
  canonical JSON of the record).  :meth:`AuditTrail.verify` re-walks the file
  and raises :class:`AuditIntegrityError` on any of: a rewritten line, a
  deleted line, a reordered line, a sequence gap or a broken chain.  Editing
  the file behind the store's back is therefore *detected*, not silently
  accepted.

Paths
-----
* Injectable: ``AuditTrail(path)`` wins, then the ``CASHFLOW_AUDIT_FILE``
  environment variable (the same shape as the approvals-path fix in L7),
  then the repository runtime default ``data/audit.jsonl`` (derived from this
  module's location, so it never depends on ``$HOME``).
* Construction is inert: it neither reads nor creates anything on disk.  The
  first :meth:`AuditTrail.append` resumes ``seq``/``prev`` from the bounded
  tail of an existing file, creates the parent directory if needed and opens
  the append handle.  :meth:`read`, :meth:`entries` and :meth:`verify` remain
  the explicit full-history loaders.
* ``AuditTrail(None)`` is a deliberate no-op sink: records are kept in
  memory for this session only and nothing is written to disk.

Phase 4 recording points (designed, not implemented)
---------------------------------------------------
``KIND_AGENT_DELEGATION`` and ``KIND_VERIFICATION`` are reserved kinds.  The
store accepts arbitrary extra keyword fields on :meth:`AuditTrail.append`, so
a delegation (agent, task id) or a verification (verdict, evidence) event can
be recorded later without a schema change.  Nothing in this phase raises or
acts on them; :meth:`cashflow.engine.CashFlowEngine.record_event` is the
engine-side hook.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import threading
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

__all__ = [
    "AuditTrail",
    "AuditIntegrityError",
    "KIND_TRANSITION",
    "KIND_RESTORE",
    "KIND_AGENT_DELEGATION",
    "KIND_VERIFICATION",
    "RESERVED_KINDS",
    "GENESIS_HASH",
    "default_audit_path",
]

#: Hash that precedes the first record in a chain.
GENESIS_HASH = "0" * 64

#: Live kinds recorded by the engine today.
KIND_TRANSITION = "transition"
KIND_RESTORE = "restore"

#: Reserved recording points for Phase 4 (agent delegation, verification).
KIND_AGENT_DELEGATION = "agent_delegation"
KIND_VERIFICATION = "verification"
RESERVED_KINDS = frozenset({KIND_AGENT_DELEGATION, KIND_VERIFICATION})

#: Bytes read from the tail of an existing log to resume ``seq``/``prev``.
_TAIL_WINDOW = 256 * 1024


class AuditIntegrityError(RuntimeError):
    """The stored audit chain does not verify (tamper, truncation or reorder)."""


def default_audit_path() -> str:
    """Resolve the audit path: ``CASHFLOW_AUDIT_FILE`` else ``data/audit.jsonl``.

    The fallback is the repository's own runtime area, derived from this
    module's location (``src/cashflow/audit.py`` -> three parents up) so it
    holds even when the process runs with a different ``$HOME`` or none.
    """
    override = os.environ.get("CASHFLOW_AUDIT_FILE")
    if override:
        return override
    repo_root = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    )
    return os.path.join(repo_root, "data", "audit.jsonl")


def _compact(payload: Dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def _digest(prev_hash: str, payload: Dict[str, Any]) -> str:
    material = (prev_hash + _compact(payload)).encode("utf-8")
    return hashlib.sha256(material).hexdigest()


class AuditTrail:
    """Append-only JSONL audit trail with a per-session in-memory projection.

    Iterating the trail yields the records appended *by this instance during
    this process*, in order, as plain dicts.  That keeps the previous
    in-memory contract (``engine.audit`` as an ordered list of record dicts)
    working.  The full durable history is :meth:`entries`.
    """

    def __init__(self, path: Optional[str] = None) -> None:
        self.path: Optional[str] = str(path) if path is not None else None
        self._session: List[Dict[str, Any]] = []
        self._seq = 0
        self._prev_hash = GENESIS_HASH
        self._size = 0
        self._lock = threading.Lock()
        self._fh: Any = None
        # Inert by design: no read, no makedirs, no open.  The first append
        # calls _ensure_open(), which resumes and opens the handle.

    # ------------------------------------------------------------------ #
    # resume / write
    # ------------------------------------------------------------------ #
    def _ensure_open(self) -> None:
        """Resume from the stored tail and open the append handle, once."""
        if not self.path or self._fh is not None:
            return
        self._resume()
        parent = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(parent, exist_ok=True)
        self._fh = open(self.path, "a", encoding="utf-8")
        self._size = os.path.getsize(self.path)

    def _resume(self) -> None:
        """Continue ``seq`` and the hash chain from the last stored record."""
        last = self._last_stored_record()
        if last is not None:
            self._seq = int(last["seq"])
            self._prev_hash = str(last["hash"])

    def _refresh_if_grown(self) -> None:
        """Re-read tail state when another writer appended since our last write.

        Keeps two live instances on one file (the web server creates a session
        per start) from re-using a sequence number.  A single-writer file is
        unaffected: the size is unchanged, so no extra read happens.
        """
        path = self.path
        if not path:
            return
        try:
            size = os.path.getsize(path)
        except OSError:
            return
        if size != self._size:
            self._resume()
            self._size = size

    def _last_stored_record(self) -> Optional[Dict[str, Any]]:
        path = self.path
        if not path:
            return None
        try:
            size = os.path.getsize(path)
        except OSError:
            return None
        if size == 0:
            return None
        window = min(size, _TAIL_WINDOW)
        with open(path, "rb") as fh:
            fh.seek(size - window)
            tail = fh.read().decode("utf-8", errors="replace")
        lines = [ln for ln in tail.splitlines() if ln.strip()]
        for line in reversed(lines):
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue  # partial first line of the window
            if "seq" in record and "hash" in record:
                return record
        # Window held no complete record: fall back to a full scan.
        last: Optional[Dict[str, Any]] = None
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if "seq" in record and "hash" in record:
                    last = record
        return last

    def append(
        self,
        *,
        kind: str = KIND_TRANSITION,
        invoice: str = "",
        from_status: str = "",
        to_status: str = "",
        by: str = "",
        author: str = "",
        host: str = "",
        detail: str = "",
        **extra: Any,
    ) -> Dict[str, Any]:
        """Append one record and return it.  There is no edit/delete path.

        ``extra`` carries Phase-4 fields (agent, task id, verdict, evidence)
        through unchanged; nothing here interprets them.  Every record carries
        an author (defaults to the acting ``by``) and a host (the machine
        that wrote the record) so a tenant audit trail can name who wrote it
        and where, even when the older rows predate those fields.
        """
        with self._lock:
            self._ensure_open()
            self._refresh_if_grown()
            record: Dict[str, Any] = {
                "seq": self._seq + 1,
                "ts": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
                "kind": kind,
                "invoice": invoice,
                "from": from_status,
                "to": to_status,
                "by": by,
                "detail": detail,
            }
            record.update(extra)
            record["author"] = author or by
            record["host"] = host or socket.gethostname()
            record["prev"] = self._prev_hash
            record["hash"] = _digest(self._prev_hash, record)

            if self._fh is not None:
                self._fh.write(_compact(record) + "\n")
                self._fh.flush()
                os.fsync(self._fh.fileno())
                self._size = self._fh.tell()

            self._seq = record["seq"]
            self._prev_hash = record["hash"]
            self._session.append(record)
        return record

    # ------------------------------------------------------------------ #
    # read
    # ------------------------------------------------------------------ #
    def __iter__(self) -> Iterator[Dict[str, Any]]:
        """This session's records, in order (the old in-memory list view)."""
        return iter(self._session)

    def __len__(self) -> int:
        return len(self._session)

    @property
    def count(self) -> int:
        """Number of records this instance has appended."""
        return len(self._session)

    @property
    def last_seq(self) -> int:
        return self._seq

    def entries(self) -> Iterator[Dict[str, Any]]:
        """Yield every stored record in order after verifying the chain."""
        self.verify()
        yield from self._scan()

    def read(self) -> List[Dict[str, Any]]:
        """Return the full verified history as a list of records."""
        return list(self.entries())

    def _scan(self) -> Iterator[Dict[str, Any]]:
        if not self.path or not os.path.exists(self.path):
            return
        with open(self.path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                yield json.loads(line)

    def verify(self) -> int:
        """Re-walk the file and validate seq continuity plus the hash chain.

        :returns: number of verified records.
        :raises AuditIntegrityError: on a broken link, gap or reorder.
        """
        if not self.path or not os.path.exists(self.path):
            return 0
        expected_seq = 1
        prev_hash = GENESIS_HASH
        count = 0
        with open(self.path, "r", encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, start=1):
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise AuditIntegrityError(
                        f"audit line {lineno} is not valid JSON: {exc}"
                    ) from exc
                stored_hash = record.pop("hash", None)
                if record.get("seq") != expected_seq:
                    raise AuditIntegrityError(
                        f"audit line {lineno}: seq {record.get('seq')} "
                        f"does not follow {expected_seq - 1} (gap, reorder or "
                        f"deleted record)"
                    )
                if record.get("prev") != prev_hash:
                    raise AuditIntegrityError(
                        f"audit seq {record['seq']}: prev hash does not match "
                        f"the previous record (rewritten or reordered record)"
                    )
                expected_hash = _digest(prev_hash, record)
                if stored_hash != expected_hash:
                    raise AuditIntegrityError(
                        f"audit seq {record['seq']}: stored hash does not match "
                        f"its content (record was rewritten)"
                    )
                prev_hash = stored_hash  # type: ignore[assignment]
                expected_seq += 1
                count += 1
        return count

    # ------------------------------------------------------------------ #
    # lifecycle
    # ------------------------------------------------------------------ #
    def close(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None

    def __enter__(self) -> "AuditTrail":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"AuditTrail(path={self.path!r}, session={len(self._session)}, last_seq={self._seq})"
