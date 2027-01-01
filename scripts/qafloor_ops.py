#!/usr/bin/env python3
"""Qafloor operator CLI: tenant admin, backup/restore drill, 15-user load test.

No secrets printed except invite token once at creation (operator hands it to
the invited user through a private channel).
"""
from __future__ import annotations
import argparse, json, shutil, sqlite3, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from cashflow.tenancy import TenantStore  # noqa: E402

def backup(db: Path, out: Path) -> dict:
    if not db.exists(): raise SystemExit(f'backup refused: {db} missing')
    src = sqlite3.connect(db); dst = sqlite3.connect(out)
    with dst: src.backup(dst)
    dst.close(); src.close()
    return {"backup": str(out), "bytes": out.stat().st_size}

def restore(backup_file: Path, db: Path) -> dict:
    shutil.copyfile(backup_file, db)
    store = TenantStore(db)
    ok = store.global_kill_switch_on() in (True, False)
    store.close()
    return {"restored": str(db), "readable": ok}

def load_test(users: int = 15) -> dict:
    """15 tenants, concurrent pack+quota+isolation checks. In-memory per store
    is single-process; use temp file so threads share one DB."""
    import tempfile, os
    fd, path = tempfile.mkstemp(suffix=".db"); os.close(fd)
    store = TenantStore(path)
    tenants = []
    for i in range(users):
        t = store.create_tenant(f"judge-{i+1}", daily_qa_quota=20, ttl_days=30)
        tid = t["id"] if "id" in t else t["tenant_id"]
        inv = store.invite_user(tid, f"judge{i+1}@example.com", "director")
        sess = store.accept_invite(inv["token"] if "token" in inv else inv["invite_token"],
                            password=os.urandom(24).hex())
        tenants.append((tid, sess["session_token"]))
    start = time.time(); errors = []
    def work(idx_tid_sess):
        i, (tid, tok) = idx_tid_sess
        try:
            s = TenantStore(path)
            s.authorize(tok, tid, "director")
            s.consume_quota(tid, 1, session_token=tok)
            pack = s.create_pack(tid, f"pack-{i}", {"floor": -82000}, session_token=tok)
            pid = pack["id"] if "id" in pack else pack["pack_id"]
            assert s.get_pack(tid, pid) is not None
            other = tenants[(i + 1) % users][0]
            assert s.get_pack(other, pid) is None, "cross-tenant leak"
            s.close()
        except Exception as e:  # noqa: BLE001
            errors.append(f"{i}: {type(e).__name__}: {e}")
    with ThreadPoolExecutor(max_workers=min(users, 15)) as ex:
        list(ex.map(work, enumerate(tenants)))
    elapsed = round(time.time() - start, 3)
    store.close(); os.unlink(path)
    return {"users": users, "errors": errors, "seconds": elapsed,
            "isolation": "pass" if not errors else "FAIL"}

def main() -> int:
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("create-tenant", "invite", "kill", "backup", "restore", "load-test"):
        p = sub.add_parser(name); p.add_argument("--db", default="data/qafloor-tenants.db")
        p.add_argument("--name"); p.add_argument("--tenant"); p.add_argument("--email")
        p.add_argument("--role", default="director"); p.add_argument("--out")
        p.add_argument("--users", type=int, default=15)
        p.add_argument("--global-kill", action="store_true")
    a = ap.parse_args()
    if a.cmd == "load-test":
        r = load_test(a.users); print(json.dumps(r)); return 0 if not r["errors"] else 1
    if a.cmd == "backup":
        print(json.dumps(backup(Path(a.db), Path(a.out or "data/qafloor-backup.db")))); return 0
    if a.cmd == "restore":
        print(json.dumps(restore(Path(a.out), Path(a.db)))); return 0
    store = TenantStore(a.db)
    if a.cmd == "create-tenant":
        print(json.dumps(store.create_tenant(a.name or "tenant", ttl_days=30), default=str))
    elif a.cmd == "invite":
        print(json.dumps(store.invite_user(a.tenant, a.email, a.role), default=str))
    elif a.cmd == "kill":
        if a.global_kill: print(json.dumps({"global_kill": store.set_global_kill_switch(True)}))
        else: print(json.dumps(store.set_tenant_kill_switch(a.tenant, True), default=str))
    store.close(); return 0

if __name__ == "__main__":
    raise SystemExit(main())
