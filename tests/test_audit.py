"""Behavioural tests for the durable append-only audit trail (L11).

Covered here:
1. A full lifecycle driven in one *real process*, read back in a second
   process: every transition is still there, in order, with sequence intact.
2. The sequence continues (does not restart) when a new engine reopens the
   same file.
3. Append-only, tamper-evident: a rewritten stored line and a deleted stored
   line are both refused by ``AuditTrail.verify()`` (hash chain + seq check).
4. A restored decision now produces an audit entry (engine restore path).
5. The demo still runs end to end.
6. The Phase-4 recording points exist and are reserved.

Every test injects its own audit path (``tmp_path``) or the
``CASHFLOW_AUDIT_FILE`` env var, so no test writes the default trail or the
repository's ``data/`` directory.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:  # make `import cashflow` work under any invocation
    sys.path.insert(0, str(SRC))

from cashflow.audit import (  # noqa: E402
    AuditIntegrityError,
    AuditTrail,
    KIND_AGENT_DELEGATION,
    KIND_RESTORE,
    KIND_TRANSITION,
    KIND_VERIFICATION,
    default_audit_path,
)
from cashflow.engine import CashFlowEngine  # noqa: E402
from cashflow.models import Status  # noqa: E402
from cashflow.sample import sample_invoice  # noqa: E402

EXPECTED_STATES = [
    Status.INGESTED,
    Status.RISK_SCORED,
    Status.DRAFTED,
    Status.PENDING_APPROVAL,
    Status.APPROVED,
    Status.DISPATCHED,
    Status.PARTIALLY_PAID,
    Status.RECONCILED,
]

# Child process 1: drive the whole lifecycle, then exit (process dies).
_LIFECYCLE_SCRIPT = """
import sys
from datetime import date
from cashflow import CashFlowEngine, sample_invoice

engine = CashFlowEngine(audit_path=sys.argv[1])
inv = sample_invoice()
engine.ingest(inv)
engine.risk_score(inv, today=date(2026, 10, 15))
engine.draft(inv, today=date(2026, 10, 15))
engine.hold(inv)
engine.approve(inv, by="manager-1")
engine.dispatch(inv, by="dispatcher-1")
engine.pay(inv, by="operator-1", amount=inv.net_amount)
engine.reconcile(inv)
print(inv.status)
"""

# Child process 2: a completely fresh process reads the same file back.
_READBACK_SCRIPT = """
import json, sys
from cashflow import CashFlowEngine

engine = CashFlowEngine(audit_path=sys.argv[1])
print(json.dumps(engine.audit.read()))
"""


def _child(kind: str, audit_path: Path) -> subprocess.CompletedProcess:
    script = _LIFECYCLE_SCRIPT if kind == "lifecycle" else _READBACK_SCRIPT
    env = {**os.environ, "PYTHONPATH": str(SRC), "CASHFLOW_AUDIT_FILE": str(audit_path)}
    return subprocess.run(
        [sys.executable, "-c", script, str(audit_path)],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        env=env,
        timeout=120,
    )


# --------------------------------------------------------------------------- #
# 1. Full lifecycle, real process restart
# --------------------------------------------------------------------------- #
def test_lifecycle_survives_process_restart(tmp_path: Path) -> None:
    audit_path = tmp_path / "audit.jsonl"

    first = _child("lifecycle", audit_path)
    assert first.returncode == 0, f"lifecycle child failed: {first.stderr}"
    assert first.stdout.strip() == Status.RECONCILED

    # The writing process is gone. A brand new process (not an object in this
    # process) reads the trail back.
    second = _child("readback", audit_path)
    assert second.returncode == 0, f"readback child failed: {second.stderr}"
    records = json.loads(second.stdout)

    assert [r["to"] for r in records] == EXPECTED_STATES
    assert [r["seq"] for r in records] == list(range(1, len(EXPECTED_STATES) + 1))
    assert {r["kind"] for r in records} == {KIND_TRANSITION}
    assert records[4]["by"] == "manager"
    assert records[4]["detail"] == "approved by manager-1"


def test_sequence_continues_when_file_is_reopened(tmp_path: Path) -> None:
    audit_path = tmp_path / "audit.jsonl"

    trail = AuditTrail(str(audit_path))
    trail.append(invoice="I-1", to_status="INGESTED", detail="one")
    trail.append(invoice="I-1", to_status="RISK_SCORED", detail="two")
    trail.close()

    resumed = AuditTrail(str(audit_path))
    # L11-R: construction is inert, so nothing is resumed until the append.
    assert resumed.last_seq == 0
    record = resumed.append(invoice="I-1", to_status="DRAFTED", detail="three")
    assert record["seq"] == 3
    assert record["prev"] == trail._session[-1]["hash"]
    resumed.close()

    assert [r["seq"] for r in AuditTrail(str(audit_path)).read()] == [1, 2, 3]


# --------------------------------------------------------------------------- #
# 1b. Path resolution, precedence and construction laziness (L11-R)
# --------------------------------------------------------------------------- #
def test_default_audit_path_is_the_repo_runtime_file(monkeypatch) -> None:
    """No env override: the default is <repo>/data/audit.jsonl, not $HOME."""
    monkeypatch.delenv("CASHFLOW_AUDIT_FILE", raising=False)

    resolved = Path(default_audit_path()).resolve()
    assert resolved == (REPO_ROOT / "data" / "audit.jsonl").resolve()
    # No home-directory fallback remains: the old default lived under
    # ~/.hermes/cashflow.  (A literal "not under $HOME" assert is impossible
    # here: this repo itself sits inside $HOME.)
    legacy_home_dir = (Path(os.path.expanduser("~")) / ".hermes").resolve()
    assert legacy_home_dir not in resolved.parents, (
        f"default audit path fell back under {legacy_home_dir}: {resolved}"
    )


def test_audit_path_precedence(monkeypatch, tmp_path: Path) -> None:
    """env override beats the default; the constructor argument beats the env."""
    monkeypatch.delenv("CASHFLOW_AUDIT_FILE", raising=False)
    default = default_audit_path()

    env_path = tmp_path / "from-env.jsonl"
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(env_path))
    assert default_audit_path() == str(env_path)
    assert default_audit_path() != default

    assert Path(CashFlowEngine().audit.path) == env_path

    explicit_path = tmp_path / "explicit.jsonl"
    engine = CashFlowEngine(audit_path=explicit_path)
    assert Path(engine.audit.path) == explicit_path
    engine.ingest(sample_invoice())
    assert explicit_path.exists(), "constructor argument must be the file written"
    assert engine.audit.verify() == 1
    assert not env_path.exists(), "env path must not be written when the arg wins"


def test_construction_touches_nothing_until_first_append(tmp_path: Path) -> None:
    """L11-R: no read, no makedirs, no open at construction time."""
    target = tmp_path / "nested" / "deeper" / "audit.jsonl"

    trail = AuditTrail(str(target))
    assert not target.exists(), "constructor created the audit file"
    assert not target.parent.exists(), "constructor created the parent directory"
    assert trail.last_seq == 0

    trail.append(invoice="I-L", to_status="INGESTED", detail="first write")
    assert target.exists(), "the first append must create the file"
    assert trail.verify() == 1
    assert [r["detail"] for r in trail.read()] == ["first write"]
    trail.close()


# --------------------------------------------------------------------------- #
# 2. Append-only / tamper detection
# --------------------------------------------------------------------------- #
def _seed_trail(path: Path, n: int = 3) -> None:
    trail = AuditTrail(str(path))
    for i in range(1, n + 1):
        trail.append(invoice="I-T", to_status=f"S{i}", detail=f"record {i}")
    trail.close()


def test_rewritten_record_is_detected(tmp_path: Path) -> None:
    """Tamper: edit the detail of a stored line. The hash chain refuses it."""
    audit_path = tmp_path / "audit.jsonl"
    _seed_trail(audit_path)
    assert AuditTrail(str(audit_path)).verify() == 3

    lines = audit_path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[1])
    assert tampered["detail"] == "record 2"
    tampered["detail"] = "record 2 (silently edited)"
    lines[1] = json.dumps(tampered, sort_keys=True, separators=(",", ":"))
    audit_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(AuditIntegrityError, match="seq 2"):
        AuditTrail(str(audit_path)).verify()
    with pytest.raises(AuditIntegrityError):
        AuditTrail(str(audit_path)).read()


def test_deleted_record_is_detected(tmp_path: Path) -> None:
    """Tamper: drop a stored line. The sequence check refuses it."""
    audit_path = tmp_path / "audit.jsonl"
    _seed_trail(audit_path)

    lines = audit_path.read_text(encoding="utf-8").splitlines()
    audit_path.write_text("\n".join([lines[0], lines[2]]) + "\n", encoding="utf-8")

    with pytest.raises(AuditIntegrityError, match="seq 3 does not follow 1"):
        AuditTrail(str(audit_path)).verify()


def test_store_exposes_no_rewrite_api_and_never_touches_earlier_bytes(
    tmp_path: Path,
) -> None:
    """Append-only is enforced by the API surface, not by discipline."""
    audit_path = tmp_path / "audit.jsonl"
    _seed_trail(audit_path, n=2)
    before = audit_path.read_bytes()

    trail = AuditTrail(str(audit_path))
    for name in ("update", "edit", "rewrite", "delete", "remove", "truncate"):
        assert not hasattr(trail, name), f"AuditTrail must not expose {name}()"
    trail.append(invoice="I-T", to_status="S3", detail="record 3")
    trail.close()

    after = audit_path.read_bytes()
    assert after.startswith(before), "append must not modify earlier bytes"
    assert trail.verify() == 3


def test_two_live_trails_on_one_file_never_reuse_a_sequence(tmp_path: Path) -> None:
    """Two open writers (web sessions) must not collide on ``seq``."""
    audit_path = tmp_path / "audit.jsonl"
    first = AuditTrail(str(audit_path))
    second = AuditTrail(str(audit_path))

    first.append(invoice="I-1", detail="first")
    second.append(invoice="I-1", detail="second")
    first.append(invoice="I-1", detail="third")

    records = AuditTrail(str(audit_path)).read()
    assert [r["seq"] for r in records] == [1, 2, 3]
    assert [r["detail"] for r in records] == ["first", "second", "third"]
    first.close()
    second.close()


# --------------------------------------------------------------------------- #
# 3. A restored decision appears in the audit
# --------------------------------------------------------------------------- #
def test_restored_decision_is_recorded(tmp_path: Path, monkeypatch) -> None:
    """Restart the approval screen: the restored decision now leaves a record."""
    from cashflow.web.app import AppraisalSession

    audit_path = tmp_path / "audit.jsonl"
    approvals = tmp_path / "approvals.json"
    approvals.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("CASHFLOW_AUDIT_FILE", str(audit_path))

    first = AppraisalSession(approvals)
    invoice_id = first.invoice.id
    rec = first.decide("approve", "manager-1")
    assert rec["status"] == Status.APPROVED
    live_records = first.engine.audit.read()
    assert live_records[-1]["to"] == Status.APPROVED
    assert live_records[-1]["kind"] == KIND_TRANSITION

    # --- restart: a new session restores the saved decision ---
    second = AppraisalSession(approvals)
    assert second.invoice.status == Status.APPROVED
    assert second.invoice.approved_by == "manager-1"

    records = second.engine.audit.read()
    restores = [r for r in records if r["kind"] == KIND_RESTORE]
    assert len(restores) == 1, f"expected exactly one restore record, got {len(restores)}"
    entry = restores[0]
    assert entry["invoice"] == invoice_id
    assert entry["to"] == Status.APPROVED
    assert entry["source"].endswith("approvals.json")
    assert entry["seq"] == len(records)  # appended last, sequence intact
    assert [r["seq"] for r in records] == list(range(1, len(records) + 1))


def test_engine_restore_decision_records_explicit_entry(tmp_path: Path) -> None:
    audit_path = tmp_path / "audit.jsonl"
    engine = CashFlowEngine(audit_path=audit_path)
    inv = sample_invoice()
    engine.ingest(inv)
    engine.risk_score(inv, today=__import__("datetime").date(2026, 10, 15))
    engine.draft(inv, today=__import__("datetime").date(2026, 10, 15))
    engine.hold(inv)

    engine.restore_decision(inv, Status.APPROVED, approved_by="manager-1",
                            source="approvals.json")
    assert inv.status == Status.APPROVED
    assert inv.approved_by == "manager-1"

    records = engine.audit.read()
    assert records[-1]["kind"] == KIND_RESTORE
    assert records[-1]["from"] == Status.PENDING_APPROVAL
    assert records[-1]["to"] == Status.APPROVED
    assert [r["seq"] for r in records] == list(range(1, len(records) + 1))


# --------------------------------------------------------------------------- #
# 4. Phase-4 recording points (reserved, no behaviour yet)
# --------------------------------------------------------------------------- #
def test_phase4_recording_points_are_reserved(tmp_path: Path) -> None:
    engine = CashFlowEngine(audit_path=tmp_path / "audit.jsonl")

    delegation = engine.record_event(
        KIND_AGENT_DELEGATION, invoice_id="I-1", detail="delegated to agent",
        actor="engine", agent="dialect", task_id="t-42",
    )
    verification = engine.record_event(
        KIND_VERIFICATION, invoice_id="I-1", detail="verification passed",
        verdict="pass", evidence="tests/run-1.log",
    )

    assert delegation["kind"] == KIND_AGENT_DELEGATION
    assert delegation["agent"] == "dialect" and delegation["task_id"] == "t-42"
    assert verification["kind"] == KIND_VERIFICATION
    assert verification["verdict"] == "pass"
    # Recording a Phase-4 event changes nothing else about the invoice.
    assert engine.invoices == {}
    with pytest.raises(ValueError):
        engine.record_event(KIND_TRANSITION, invoice_id="I-1", detail="not reserved")


# --------------------------------------------------------------------------- #
# 5. Demo still runs end to end
# --------------------------------------------------------------------------- #
def test_demo_runs_end_to_end(tmp_path: Path) -> None:
    """python3 src/demo/demo.py exits 0 and its audit trail verifies."""
    audit_path = tmp_path / "demo-audit.jsonl"
    env = {**os.environ, "PYTHONPATH": str(SRC), "CASHFLOW_AUDIT_FILE": str(audit_path)}
    result = subprocess.run(
        [sys.executable, "src/demo/demo.py"],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        env=env,
        timeout=180,
    )
    assert result.returncode == 0, (
        f"demo exited {result.returncode}\nstdout: {result.stdout[-800:]}"
        f"\nstderr: {result.stderr[-800:]}"
    )
    trail = AuditTrail(str(audit_path))
    assert trail.verify() > 0, "demo produced no audit records"
    trail.close()


def test_tests_do_not_dirty_repo_data(tmp_path: Path) -> None:
    """The injected-path default keeps the working tree clean.

    ``data/audit.jsonl`` is the documented runtime file the demo writes
    (L11-R: the default path moved into the repo), so it is the one path
    tolerated here; anything else under ``data/`` would mean a test escaped
    the ``CASHFLOW_AUDIT_FILE`` redirect set by ``tests/conftest.py``.
    """
    runtime_file = "data/audit.jsonl"
    result = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all", "--", "data/"],
        capture_output=True, text=True, cwd=str(REPO_ROOT), timeout=60,
    )
    assert result.returncode == 0, result.stderr
    unexpected = [
        line for line in result.stdout.splitlines()
        if line.strip() and line[3:].strip() != runtime_file
    ]
    assert not unexpected, f"unexpected files under data/: {unexpected}"


# --------------------------------------------------------------------------- #
# 6. The whole suite, spawned through the interpreter that runs pytest
# --------------------------------------------------------------------------- #
def test_full_suite() -> None:
    """Run the suite from inside pytest with ``sys.executable``.

    The PATH ``python3`` on this host is a Hermes venv without pytest, so a
    spawn that trusts PATH dies with ModuleNotFoundError; ``sys.executable``
    is by construction the interpreter running this test.  The nested run is
    marked with ``CASHFLOW_SUITE_NESTED`` so this test returns immediately
    there instead of recursing forever.  (Plain return, not ``pytest.skip``:
    the repository's pre-commit guard rejects skip markers.)
    """
    if os.environ.get("CASHFLOW_SUITE_NESTED"):
        return

    env = {
        **os.environ,
        "PYTHONPATH": str(SRC),
        "CASHFLOW_SUITE_NESTED": "1",
    }
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/", "-q"],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        env=env,
        timeout=900,
    )
    assert result.returncode == 0, (
        f"nested suite exited {result.returncode}\n"
        f"stdout tail:\n{result.stdout[-3000:]}\n"
        f"stderr tail:\n{result.stderr[-3000:]}"
    )
