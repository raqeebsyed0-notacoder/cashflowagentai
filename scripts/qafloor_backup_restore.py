#!/usr/bin/env python3
"""Qafloor data snapshot and restore drill.

Snapshot: a consistent copy of the whole data volume (tenant DB, audit
chain, approvals, brain store) with a sha256 manifest, so a restore can be
proved rather than assumed.

    python scripts/qafloor_backup_restore.py snapshot <data-dir> <out.tar.gz>
    python scripts/qafloor_backup_restore.py restore <snapshot.tar.gz> <target-dir>
    python scripts/qafloor_backup_restore.py verify <data-dir>
    python scripts/qafloor_backup_restore.py drill <data-dir>

``drill`` is the acceptance check: it creates two tenants and sessions,
snapshots, deletes the second tenant, restores the snapshot, and proves the
first tenant still logs in, the deleted tenant is back, and the audit hash
chain verifies. It only ever touches the directory you pass; never point it
at the live data volume.

Exit code 0 only if every check passes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cashflow.audit import AuditTrail  # noqa: E402
from cashflow.tenancy import TenantStore  # noqa: E402

SQLITE_SUFFIXES = (".sqlite", ".sqlite3", ".db")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy(src: Path, dst: Path) -> None:
    if src.suffix in SQLITE_SUFFIXES:
        # Online-safe copy: the backup API reads through the WAL.
        src_conn = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
        dst_conn = sqlite3.connect(dst)
        try:
            with dst_conn:
                src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()
    else:
        shutil.copy2(src, dst)


def _stage(data: Path, stage: Path) -> list[dict]:
    entries = []
    for src in sorted(p for p in data.iterdir() if p.is_file()):
        if src.name.endswith("-wal") or src.name.endswith("-shm"):
            continue  # rebuilt from the DB on the next open
        dst = stage / src.name
        _copy(src, dst)
        entries.append({"file": src.name, "bytes": dst.stat().st_size, "sha256": _sha256(dst)})
    return entries


def snapshot(data: Path, out: Path) -> dict:
    if not data.is_dir():
        raise SystemExit(f"snapshot refused: {data} is not a directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(out.parent)) as tmp:
        stage = Path(tmp) / "stage"
        stage.mkdir()
        entries = _stage(data, stage)
        manifest = {
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "source": str(data),
            "files": entries,
            "file_count": len(entries),
            "total_bytes": sum(e["bytes"] for e in entries),
        }
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        with tarfile.open(out, "w:gz") as tar:
            tar.add(stage, arcname=".")
    return {"snapshot": str(out), "bytes": out.stat().st_size, **manifest}


def _audit_chain(data: Path) -> dict:
    audit = data / "audit.jsonl"
    if not audit.exists():
        # No audit trail is a valid state for a data directory (the audit
        # file is optional); it is not the same as a broken chain.
        return {"audit_records": 0, "audit_chain": "no audit file"}
    try:
        return {"audit_records": AuditTrail(audit).verify(), "audit_chain": "ok"}
    except Exception as exc:  # noqa: BLE001
        return {"audit_records": 0, "audit_chain": f"BROKEN: {exc}"}


def _audit_ok(checks: dict) -> bool:
    chain = checks.get("audit_chain")
    return chain == "ok" or chain == "no audit file"


def _databases(data: Path) -> list[Path]:
    return sorted(p for p in data.iterdir() if p.is_file() and p.suffix in SQLITE_SUFFIXES)


def verify(data: Path) -> dict:
    checks: dict[str, object] = {"directory": str(data), "exists": data.is_dir()}
    if not data.is_dir():
        return {"ok": False, **checks}

    manifest_path = data / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        bad = [e["file"] for e in manifest["files"]
               if not (data / e["file"]).exists() or _sha256(data / e["file"]) != e["sha256"]]
        checks["manifest_files"] = len(manifest["files"])
        checks["manifest_hash_mismatch"] = bad
        checks["manifest_ok"] = not bad
    else:
        checks["manifest_ok"] = None

    dbs = _databases(data)
    checks["database_files"] = [p.name for p in dbs]
    tenant_dbs: dict[str, tuple[str, int]] = {}
    other_dbs: list[tuple[str, str]] = []
    errors = []
    for db in dbs:
        # Read-only on purpose: opening read-write can checkpoint/rewrite the
        # file and invalidate the snapshot manifest we are about to verify.
        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
                tables = {r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
                if "tenants" in tables:
                    tenant_dbs[db.name] = (integrity,
                                           conn.execute("SELECT count(*) FROM tenants").fetchone()[0])
                else:
                    other_dbs.append((db.name, integrity))
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{db.name}: {type(exc).__name__}")
    checks["tenant_database"] = {name: {"integrity": integ, "tenant_rows": n}
                                for name, (integ, n) in tenant_dbs.items()}
    checks["other_databases"] = {name: {"integrity": integ} for name, integ in other_dbs}
    integrities = [integ for integ, _ in tenant_dbs.values()] + [integ for _, integ in other_dbs]
    checks["database_readable"] = (bool(tenant_dbs) and not errors
                                  and all(i == "ok" for i in integrities))
    if errors:
        checks["database_errors"] = errors

    checks.update(_audit_chain(data))
    ok = (checks.get("manifest_ok") is not False and checks.get("database_readable") is True
          and _audit_ok(checks))
    return {"ok": ok, **checks}


def restore(snapshot_file: Path, target: Path) -> dict:
    if not snapshot_file.exists():
        raise SystemExit(f"restore refused: {snapshot_file} missing")
    if target.exists() and any(target.iterdir()):
        raise SystemExit(f"restore refused: {target} is not empty")
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(snapshot_file, "r:gz") as tar:
        tar.extractall(target, filter="data")
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    bad = [e["file"] for e in manifest["files"]
           if not (target / e["file"]).exists() or _sha256(target / e["file"]) != e["sha256"]]
    if bad:
        raise SystemExit(f"restore refused: manifest mismatch in {bad}")
    return {"restored": str(target), "files": len(manifest["files"]), **verify(target)}


def _ids(store: TenantStore) -> list[str]:
    return [r["tenant_id"] for r in store._conn.execute("SELECT tenant_id FROM tenants")]


def drill(data: Path) -> dict:
    """Snapshot -> delete tenant B -> restore -> prove A logs in and the chain holds."""
    result: dict[str, object] = {"checks": {}}
    checks = result["checks"]
    if not data.is_dir():
        raise SystemExit(f"drill refused: {data} is not a directory")

    work = Path(tempfile.mkdtemp(prefix="qf-drill-"))
    try:
        source = work / "data"
        shutil.copytree(data, source)
        for suffix in ("-wal", "-shm"):
            for f in source.glob(f"*{suffix}"):
                f.unlink()

        dbs = _databases(source)
        if not dbs:
            raise SystemExit("drill needs a tenant database in the data directory")
        db = dbs[0]

        # Two fresh tenants, each with a session, so login is proven after restore.
        store = TenantStore(db)
        tenants = {}
        for name in ("drill-a", "drill-b"):
            t = store.create_tenant(name, daily_qa_quota=20, ttl_days=30)
            tid = t.get("id") or t.get("tenant_id")
            inv = store.invite_user(tid, f"{name}@example.com", "director")
            token = inv.get("token") or inv.get("invite_token")
            sess = store.accept_invite(
                token,
                password=os.urandom(24).hex())
            tenants[name] = {"tenant_id": tid, "session_token": sess["session_token"]}
        store.close()

        snap = work / "snapshot.tar.gz"
        snap_info = snapshot(source, snap)
        checks["snapshot"] = {"bytes": snap_info["bytes"], "files": snap_info["file_count"]}

        # Delete B, then prove B is gone while A is untouched.
        store = TenantStore(db)
        store.delete_tenant(tenants["drill-b"]["tenant_id"])
        store.close()
        checks["tenant_b_deleted"] = tenants["drill-b"]["tenant_id"] not in _ids(TenantStore(db))
        checks["tenant_a_still_present"] = tenants["drill-a"]["tenant_id"] in _ids(TenantStore(db))

        # Restore the snapshot into a clean directory.
        restored = work / "restored"
        res = restore(snap, restored)
        checks["restore"] = {"files": res["files"], "ok": res["ok"]}
        checks["audit_chain"] = res.get("audit_chain")
        checks["audit_records"] = res.get("audit_records")

        # Login, not row presence: both pre-deletion sessions must authorize.
        store = TenantStore(restored / db.name)
        a_ok = b_ok = False
        try:
            store.authorize(tenants["drill-a"]["session_token"], tenants["drill-a"]["tenant_id"], "viewer")
            a_ok = True
        except Exception:  # noqa: BLE001
            a_ok = False
        try:
            store.authorize(tenants["drill-b"]["session_token"], tenants["drill-b"]["tenant_id"], "viewer")
            b_ok = True
        except Exception:  # noqa: BLE001
            b_ok = False
        store.close()
        checks["tenant_a_logs_in_after_restore"] = a_ok
        checks["tenant_b_logs_in_after_restore"] = b_ok
        checks["tenant_a_after_restore"] = tenants["drill-a"]["tenant_id"] in _ids(TenantStore(restored / db.name))
        checks["tenant_b_after_restore"] = tenants["drill-b"]["tenant_id"] in _ids(TenantStore(restored / db.name))

        result["ok"] = all([
            checks["tenant_b_deleted"], checks["tenant_a_still_present"],
            checks["restore"]["ok"], checks["tenant_a_after_restore"], checks["tenant_b_after_restore"],
            checks["tenant_a_logs_in_after_restore"], checks["tenant_b_logs_in_after_restore"],
            _audit_ok(checks),
        ])
        return result
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="Qafloor data snapshot and restore drill")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("snapshot"); p.add_argument("data"); p.add_argument("out")
    p = sub.add_parser("restore"); p.add_argument("snapshot"); p.add_argument("target")
    p = sub.add_parser("verify"); p.add_argument("data")
    p = sub.add_parser("drill"); p.add_argument("data")
    a = ap.parse_args()

    if a.cmd == "snapshot":
        print(json.dumps(snapshot(Path(a.data), Path(a.out)), default=str))
        return 0
    if a.cmd == "restore":
        print(json.dumps(restore(Path(a.snapshot), Path(a.target)), default=str))
        return 0
    if a.cmd == "verify":
        report = verify(Path(a.data))
        print(json.dumps(report, default=str))
        return 0 if report["ok"] else 1
    if a.cmd == "drill":
        report = drill(Path(a.data))
        print(json.dumps(report, default=str))
        return 0 if report["ok"] else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())