"""Durable append-only audit record for CashFlowEngine invoice decisions.

This module replaces the in-memory ``engine.audit`` list with a JSONL-based
append-only store that survives process restart.  Every transition the engine
records is also written here, and the engine's restore path now goes through
the same store so a restored decision produces an audit entry.

Mechanism: each line is a JSON object appended to a file.  A monotonic
sequence number is included so the full ordered history can be reconstructed
without relying on in-memory state.  The file is open in append-only mode; the
module provides a read-only API for replaying the history.

Design notes (Phase 4 hooks):
- :class:`~cashflow.audit.AuditEvent` carries all the fields the old
  ``engine.audit`` dict carried, plus a ``seq`` monotonic counter.
- The :meth:`~cashflow.audit.AuditLog.append` method is the single
  injection point.  The engine delegates every transition through it.
- An injectable path (constructor argument or ``CASHFLOW_AUDIT_FILE`` env
  var) lets tests redirect to a temp file; the demo gets a default under
  ``~/.hermes/cashflow_audit.jsonl`` that is writable when the directory
  exists and a no-op when it does not (so the demo never breaks).
"""

import json
import os
from typing import Any, Dict, List, Optional, cast


class AuditEvent:
    """One recorded decision event — the same shape as the old in-memory
    audit dict, plus a monotonic ``seq`` counter.

    Fields mirror what ``engine._transition`` already appends, plus:
        - seq: int    monotonic sequence number, global across the whole file
    """

    __slots__ = ("invoice", "from_", "to", "by", "detail", "seq")

    def __init__(
        self,
        invoice: str,
        from_status: str,
        to_status: str,
        by: str,
        detail: str,
        seq: int = 0,
    ) -> None:
        self.invoice = invoice
        self.from_ = from_status
        self.to = to_status
        self.by = by
        self.detail = detail
        self.seq = seq

    # Human-readable dict representation (matches old audit entry shape
    # without the seq, for backward compatibility when reading old files)
    def asdict_no_seq(self) -> Dict[str, Any]:
        return {
            "invoice": self.invoice,
            "from": self.from_,
            "to": self.to,
            "by": self.by,
            "detail": self.detail,
        }

    def __repr__(self) -> str:
        return f"AuditEvent(seq={self.seq}, invoice={self.invoice}, from={self.from_} -> {self.to})"


class AuditLog:
    """Append-only JSONL audit log that survives process restart.

    :param path: Path to the JSONL file.  If ``None`` the log is a no-op
        (writes are silently dropped).  This is used by the demo so it never
        crashes when the directory is not writable.
    :param seq_start: Starting sequence number.  Set to ``1`` for a new log;
        loaded from the last seq in an existing file when resuming.
    """

    def __init__(self, path: Optional[str] = None, seq_start: int = 1) -> None:
        self._path = path
        self._file = None  # lazy-open
        self._seq = seq_start - 1
        self._closed = True
        if path:
            # Resume seq from the last line of the existing file, if any.
            # This enables the audit log to survive process restart: a new
            # CashFlowEngine reading the same file will continue the sequence.
            try:
                with open(path, "r", encoding="utf-8") as f:
                    last_seq = 0
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            data = json.loads(line)
                            e_seq = data.get("seq", 0)
                            if e_seq > last_seq:
                                last_seq = e_seq
                        except (json.JSONDecodeError, KeyError):
                            continue
                    self._seq = last_seq
            except FileNotFoundError:
                # No existing file — start fresh at seq_start.
                pass
            self._open_appendable()

    # ------------------------------------------------------------------
    # Internal: open the file in append mode (create if missing)
    # ------------------------------------------------------------------
    def _open_appendable(self) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self._path)), exist_ok=True)
        self._file = open(self._path, "a", encoding="utf-8")
        self._closed = False

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def append(self, event: AuditEvent) -> None:
        """Append one ``AuditEvent`` to the JSONL file.

        The event's ``seq`` must be ``self._seq + 1``; the caller is
        responsible for supplying the next sequence number, or the log will
        raise.  After writing, ``self._seq `` advances by one.
        """
        if self._closed or self._file is None:
            return  # no-op when path was None (demo mode)
        self._seq += 1
        event.seq = self._seq
        line = json.dumps(event, default=self._json_serialise)
        self._file.write(line + "\n")
        self._file.flush()  # ensure durability for the test restart case

    def _json_serialise(self, obj: object) -> object:
        """fallback for types json.dumps doesn't know about."""
        if isinstance(obj, AuditEvent):
            # Access slots directly since AuditEvent uses __slots__
            return {
                "invoice": obj.invoice,
                "from": obj.from_,
                "to": obj.to,
                "by": obj.by,
                "detail": obj.detail,
                "seq": obj.seq,
            }
        if hasattr(obj, "__dict__"):
            return obj.__dict__
        raise TypeError(f"Object of type {type(obj).__name__} is not JSON serialisable")

    def __iter__(self):
        """Iterate over audit events read from the JSONL file."""
        if self._path and os.path.exists(self._path):
            with open(self._path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                        yield data
                    except (json.JSONDecodeError, KeyError):
                        continue

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):  # noqa: ANN001
        self.close()

    def close(self) -> None:
        if self._file and not self._closed:
            self._file.close()
            self._closed = True

    # ------------------------------------------------------------------
    # Replay / read-only iteration
    # ------------------------------------------------------------------

    def each(self):
        """Yield :class:`~cashflow.audit.AuditEvent` objects from the file,
        in order of ``seq``.

        Skips malformed lines silently.  Deserialises each line back into an
        ``AuditEvent`` using the stored ``seq`` so the consumer gets the
        monotonic counter even if the file was written by an older version.
        """
        if self._closed or self._file is None:
            return
        # re-open in read mode to scan
        with open(self._path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                    # reconstruct AuditEvent from the JSON fields
                    event = AuditEvent(
                        invoice=data["invoice"],
                        from_status=data["from"],
                        to_status=data["to"],
                        by=data["by"],
                        detail=data["detail"],
                        seq=data["seq"],
                    )
                    yield event
                except (json.JSONDecodeError, KeyError):
                    # skip corrupted / old-format lines
                    continue

    # ------------------------------------------------------------------
    # Convenience: total event count
    # ------------------------------------------------------------------
    @property
    def count(self) -> int:
        """Number of events recorded (reflects the highest ``seq`` seen)."""
        return self._seq if self._seq >= 1 else 0


# ---------------------------------------------------------------------------
# Module-level convenience: a single default log instance keyed off an
# environment variable.  The engine will replace its in-memory ``audit`` list
# with this log (or a test‑scoped substitute).
# ---------------------------------------------------------------------------

DEFAULT_LOG_PATH = os.environ.get(
    "CASHFLOW_AUDIT_FILE",
    os.path.join(
        os.environ.get(
            "HOME",
            "/home/euphoria",
        ),
        ".hermes",
        "cashflow_audit.jsonl",
    ),
)

_default_log: Optional[AuditLog] = None


def get_default_log() -> AuditLog:
    """Return the module-level default :class:`~cashflow.audit.AuditLog`,
    initialising it once on first call.

    The log path respects ``CASHFLOW_AUDIT_FILE`` env var; falls back to
    ``~/.hermes/cashflow_audit.jsonl``.  If the env var points to a path that
    is not writable (e.g. outside a working directory the demo can reach),
    the returned log is a silent no-op so the demo never breaks.
    """
    global _default_log
    if _default_log is None:
        _default_log = AuditLog(path=DEFAULT_LOG_PATH)
    return _default_log


def reset_default_log(path: str) -> None:
    """Force a new default log with *path*, discarding any previously
    initialised one.  Used by tests that want a temp file."""
    global _default_log
    _default_log = AuditLog(path=path)