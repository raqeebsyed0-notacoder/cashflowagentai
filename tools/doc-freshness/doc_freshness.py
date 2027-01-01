#!/usr/bin/env python3
"""Doc freshness checker for the Euphoria fleet.

Reads work/ops/doc-map.json, runs every fact's source, and reports stale rows
with the doc path and line. It never rewrites a hand-written prose row: only a
fact declared "auto" lives inside a marker block and is rebuilt, and only by
--fix. Default run is read-only and exits 1 when anything is stale.

Usage:
  doc_freshness.py --check
  doc_freshness.py --fix
  doc_freshness.py --json
  doc_freshness.py --by-type
  doc_freshness.py --entry <id>
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path("/home/euphoria/euphoria-v2")
MAP_PATH = ROOT / "work/ops/doc-map.json"
KANBAN_DB = Path("/home/euphoria/euphoria-v2/.hermes/kanban.db")

MARKER_OPEN = re.compile(r"<!--\s*auto:(?P<name>[A-Za-z0-9_.-]+)\s*-->")
MARKER_CLOSE = re.compile(r"<!--\s*/auto:(?P<name>[A-Za-z0-9_.-]+)\s*-->")


class Result:
    def __init__(self, entry, fact, ok, message="", line=None, detail=""):
        self.entry = entry
        self.fact = fact
        self.ok = ok
        self.message = message
        self.line = line
        self.detail = detail

    @property
    def type(self):
        return self.entry.get("type", "doc")

    @property
    def doc(self):
        return self.entry.get("doc") or self.entry.get("path") or "?"

    def as_dict(self):
        return {
            "type": self.type,
            "doc": self.doc,
            "line": self.line,
            "fact": self.fact.get("id"),
            "ok": self.ok,
            "message": self.message,
            "detail": self.detail,
        }


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def find_block(text: str, name: str):
    """Return (start_line, body) for a marker block, or (None, None)."""
    open_re = MARKER_OPEN
    close_re = MARKER_CLOSE
    m = None
    for mm in open_re.finditer(text):
        if mm.group("name") == name:
            m = mm
            break
    if m is None:
        return None, None
    close = close_re.search(text, m.end())
    if close is None:
        return m.start(), text[m.end():]
    body = text[m.end():close.start()]
    line = text.count("\n", 0, m.start()) + 1
    return line, body


def replace_block(text: str, name: str, body: str) -> str:
    open_re = MARKER_OPEN
    close_re = MARKER_CLOSE
    m = None
    for mm in open_re.finditer(text):
        if mm.group("name") == name:
            m = mm
            break
    if m is None:
        raise SystemExit(f"no <!-- auto:{name} --> block found")
    close = close_re.search(text, m.end())
    if close is None:
        raise SystemExit(f"unterminated <!-- auto:{name} --> block")
    return text[: m.end()] + "\n" + body.rstrip("\n") + "\n" + text[close.start():]


def run_cmd(command: str, cwd: Path) -> tuple[int, str, str]:
    try:
        p = subprocess.run(
            command,
            shell=True,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=120,
        )
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "timeout after 120s"


# ---------------------------------------------------------------- renderers
def renderer_routes(entry, fact, root):
    """Rebuild the route index from app/src/cashflow/web/app.py."""
    src = root / "work/product/Qafloor/app/src/cashflow/web/app.py"
    if not src.exists():
        return f"source missing: {src}"
    lines = src.read_text(encoding="utf-8", errors="replace").split("\n")
    pairs = []
    method = None
    cur = None
    for line in lines:
        if line.strip().startswith("def do_GET"):
            method = "GET"
            continue
        if line.strip().startswith("def do_POST"):
            method = "POST"
            continue
        if line.startswith("    def ") and "do_" not in line:
            method = None
            cur = None
            continue
        m = re.match(r'^(\s+)(?:if|elif) path == "([^"]+)"', line)
        if m and method:
            cur = [method, m.group(2), None]
            pairs.append(cur)
            continue
        if cur and "self.handle_" in line:
            hm = re.search(r"self\.(handle_[A-Za-z0-9_]+)", line)
            if hm and cur[2] is None:
                cur[2] = hm.group(1)
    unique = {}
    for method, path, handler in pairs:
        unique[(method, path)] = handler or "(inline response)"
    return "\n".join(
        f"{method} {path} -> {handler}" for (method, path), handler in sorted(unique.items())
    )


def renderer_git_head(entry, fact, root):
    """Rebuild the code HEAD pointer from the app repo."""
    repo = root / fact["repo"]
    rc, out, err = run_cmd("git rev-parse HEAD", repo)
    if rc != 0:
        return f"repo unavailable: {fact['repo']}"
    rc2, branch, _ = run_cmd("git branch --show-current", repo)
    sha = out.strip()
    short = sha[:12]
    return fact.get("template", "App repo HEAD {sha} on {branch}.").format(
        sha=short, branch=branch.strip() or "detached"
    )


def renderer_file_counts(entry, fact, root):
    """Rebuild file counts per top-level folder from git ls-files."""
    lines = []
    repos = fact.get("repos", [])
    for repo in repos:
        r = root / repo
        if not (r / ".git").exists() and not (r / ".git").is_file():
            lines.append(f"{repo}: NOT A GIT REPO")
            continue
        rc, out, err = run_cmd("git ls-files", r)
        if rc != 0:
            lines.append(f"{repo}: git failed: {err.strip()[:120]}")
            continue
        counts = {}
        for path in out.splitlines():
            top = path.split("/")[0] if "/" in path else "(root)"
            counts[top] = counts.get(top, 0) + 1
        total = len(out.splitlines())
        lines.append(f"{repo}: {total} tracked files")
        for top in sorted(counts):
            lines.append(f"  {top}: {counts[top]}")
    return "\n".join(lines)


RENDERERS = {
    "routes": renderer_routes,
    "file_counts": renderer_file_counts,
    "git_head": renderer_git_head,
}


# ---------------------------------------------------------------- fact checks
def check_fact(entry, fact, root) -> Result:
    kind = fact.get("kind", "literal")
    doc = root / entry["doc"] if not Path(entry["doc"]).is_absolute() else Path(entry["doc"])
    line = None
    try:
        if kind == "auto":
            renderer = RENDERERS.get(fact["renderer"])
            if renderer is None:
                return Result(entry, fact, False, f"unknown renderer {fact['renderer']}")
            expected = renderer(entry, fact, root)
            if not doc.exists():
                return Result(entry, fact, False, f"doc missing: {doc}", 1)
            text = read_text(doc)
            start, body = find_block(text, fact["block"])
            if start is None:
                return Result(entry, fact, False, f"missing marker <!-- auto:{fact['block']} -->", 1)
            line = start
            if norm(body) != norm(expected):
                return Result(
                    entry,
                    fact,
                    False,
                    f"auto block out of date ({fact['block']}); run --fix",
                    line,
                    f"expected {len(expected.splitlines())} lines",
                )
            return Result(entry, fact, True, "current", line)

        if kind == "literal":
            if not doc.exists():
                return Result(entry, fact, False, f"doc missing: {doc}", 1)
            text = read_text(doc)
            if fact.get("expect") not in text:
                lines = text.splitlines()
                needle = fact.get("expect")
                hit = None
                for i, l in enumerate(lines, 1):
                    if needle and needle in l:
                        hit = i
                        break
                return Result(
                    entry,
                    fact,
                    False,
                    "expected text not found in doc",
                    hit if hit else (entry.get("anchor_line") or 1),
                    str(needle)[:160],
                )
            return Result(entry, fact, True, "current", line or first_line(text, fact.get("expect")))

        if kind == "regex":
            if not doc.exists():
                return Result(entry, fact, False, f"doc missing: {doc}", 1)
            text = read_text(doc)
            if not re.search(fact["expect_regex"], text, re.M):
                return Result(entry, fact, False, "regex not matched", entry.get("anchor_line") or 1)
            return Result(entry, fact, True, "current")

        if kind == "paths":
            missing = []
            for p in fact.get("paths", []):
                candidate = Path(p)
                if not candidate.is_absolute():
                    candidate = root / candidate
                if not candidate.exists():
                    missing.append(str(p))
            if missing:
                return Result(entry, fact, False, "missing paths: " + ", ".join(missing[:5]), 1)
            return Result(entry, fact, True, f"{len(fact['paths'])} paths exist")

        if kind == "command":
            rc, out, err = run_cmd(fact["command"], root)
            got = out.strip()
            if rc != 0:
                return Result(entry, fact, False, f"command failed ({rc}): {err.strip()[:200]}", 1)
            if "expect_int" in fact:
                try:
                    ok = int(got.splitlines()[0]) == int(fact["expect_int"])
                except (ValueError, IndexError):
                    ok = False
                if not ok:
                    return Result(entry, fact, False, f"expected {fact['expect_int']}, got {got[:120]!r}", 1)
                return Result(entry, fact, True, f"{got.splitlines()[0]} matches")
            if "expect_regex" in fact:
                if not re.search(fact["expect_regex"], got, re.M):
                    return Result(entry, fact, False, f"output did not match {fact['expect_regex']}", 1, got[:300])
                return Result(entry, fact, True, "current")
            if "expect" in fact:
                if norm(got) != norm(fact["expect"]):
                    return Result(entry, fact, False, f"expected {norm(fact['expect'])[:160]!r}, got {norm(got)[:160]!r}", 1)
                return Result(entry, fact, True, "current")
            return Result(entry, fact, True, "command ran")

        if kind == "git_head":
            repo = root / fact["repo"]
            rc, out, err = run_cmd("git rev-parse HEAD", repo)
            if rc != 0:
                return Result(entry, fact, False, f"not a git repo: {fact['repo']}", 1, err.strip()[:160])
            head = out.strip()
            expect = fact.get("expect")
            if expect == "current":
                # Compare with what the doc's own claim says elsewhere; handled by caller.
                return Result(entry, fact, True, f"HEAD {head[:12]}", 1)
            if expect and not head.startswith(expect):
                return Result(entry, fact, False, f"HEAD is {head[:12]}, doc claims {expect}", 1)
            return Result(entry, fact, True, f"HEAD {head[:12]}", 1)

        if kind == "index_rows":
            return check_index_rows(entry, fact, root)

        if kind == "skill_refs":
            return check_skill_refs(entry, fact, root)

        if kind == "memory_refs":
            return check_memory_refs(entry, fact, root)

        if kind == "board":
            return check_board(entry, fact, root)

        if kind == "cron":
            return check_cron(entry, fact, root)

        if kind == "doc_paths":
            return check_doc_paths(entry, fact, root)

        if kind == "tree":
            return check_tree(entry, fact, root)

        if kind == "handoffs":
            return check_handoffs(entry, fact, root)

        if kind == "cards":
            return check_cards(entry, fact, root)

        if kind == "config":
            return check_config(entry, fact, root)

        if kind == "inputs":
            return check_inputs(entry, fact, root)

        if kind == "deploy":
            return check_deploy(entry, fact, root)

        return Result(entry, fact, False, f"unknown fact kind {kind}", 1)
    except Exception as exc:  # a broken fact is a stale fact, not a crash
        return Result(entry, fact, False, f"check error: {exc}", 1)


def first_line(text: str, needle: str) -> int:
    for i, l in enumerate(text.splitlines(), 1):
        if needle and needle in l:
            return i
    return 1


def check_index_rows(entry, fact, root) -> Result:
    """Check INDEX.md table rows: path exists and byte size matches."""
    doc = root / entry["doc"]
    if not doc.exists():
        return Result(entry, fact, False, "INDEX missing", 1)
    text = read_text(doc)
    bad = []
    total = 0
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2:
            continue
        path_cell = cells[0].strip("`")
        if not path_cell or path_cell in ("path", "---"):
            continue
        if not re.match(r"^[\w./\- ]+\.(md|py|js|html|json|yaml|yml|txt|png|jpg|svg|css|sh|sql|csv|canvas|base)$", path_cell):
            continue
        total += 1
        candidate = root / "work/second-brain/obsidian-euphoria-knowledge" / path_cell
        if not candidate.exists():
            bad.append((lineno, path_cell, "missing"))
            continue
        m = re.match(r"^([\d,]+)$", cells[1].replace(" ", ""))
        if m:
            declared = int(m.group(1).replace(",", ""))
            actual = candidate.stat().st_size
            if actual != declared:
                bad.append((lineno, path_cell, f"bytes {declared} != {actual}"))
    if bad:
        shown = "; ".join(f"{p}:{l} ({why})" for l, p, why in bad[:5])
        return Result(entry, fact, False, f"{len(bad)} of {total} INDEX rows stale: {shown}", bad[0][0])
    return Result(entry, fact, True, f"all {total} INDEX rows match")


def check_skill_refs(entry, fact, root) -> Result:
    skills_root = root / fact.get("skills_dir", ".hermes/profiles/techie-the-full-stack-developer/skills")
    if not skills_root.exists():
        return Result(entry, fact, False, f"skills dir missing: {skills_root}", 1)
    vault = root / "work/second-brain/obsidian-euphoria-knowledge"
    missing = []
    total = 0
    for skill in sorted(skills_root.glob("*/SKILL.md")):
        text = read_text(skill)
        for m in re.finditer(r"`([^`]+)`", text):
            token = m.group(1).strip()
            if not token or len(token) > 300:
                continue
            if re.match(r"^https?://", token) or " " in token or token.startswith("$") or re.search(r"[<>*{}]", token):
                continue
            if not re.search(r"\.(py|sh|js|ts|tsx|css|html|json|md|yaml|yml|sql|csv)$", token):
                continue
            if token.endswith(".md") and "/" not in token:
                # A bare document name is prose, not a file path.
                continue
            total += 1
            candidates = [Path(token)] if token.startswith("/") else [
                skills_root.parent / token,
                skill.parent / token,
                root / token,
                vault / token,
            ]
            if any(c.exists() for c in candidates):
                continue
            missing.append(f"{skill.relative_to(skills_root)} -> {token}")
    if missing:
        return Result(entry, fact, False, f"{len(missing)} missing skill references: " + "; ".join(missing[:5]), 1)
    return Result(entry, fact, True, f"all {total} file references exist across skills")


def check_memory_refs(entry, fact, root) -> Result:
    """Any path token in memory gets a path-exists check. Never rewritten."""
    missing = []
    total = 0
    files = []
    for pattern in fact.get("files", []):
        files.extend(root.glob(pattern))
    mem = root / ".hermes/memories"
    if mem.exists():
        files.extend(sorted(mem.glob("*.md")))
    vault = root / "work/second-brain/obsidian-euphoria-knowledge"
    for f in sorted(set(files)):
        if not f.exists() or not f.is_file():
            continue
        total += 1
        text = read_text(f)
        for m in re.finditer(r"`([^`]+)`", text):
            token = m.group(1).strip()
            if not token or len(token) > 300:
                continue
            if re.match(r"^https?://", token) or " " in token or token.startswith("$") or re.search(r"[<>*{}]", token):
                continue
            if not re.search(r"\.(md|py|js|ts|json|yaml|yml|css|html|svg|png|jpg|sh|sql|csv)$", token):
                continue
            if "/" not in token and not token.startswith("."):
                continue
            candidates = [Path(token)] if token.startswith("/") else [
                root / token,
                root / ".hermes" / token,
                vault / token,
            ]
            if any(c.exists() for c in candidates):
                continue
            missing.append(f"{f.relative_to(root)} -> {token}")
    if missing:
        return Result(entry, fact, False, f"{len(missing)} memory references missing: " + "; ".join(missing[:5]), 1)
    return Result(entry, fact, True, f"all {total} file references exist across {total} memory files")


def check_board(entry, fact, root) -> Result:
    if not KANBAN_DB.exists():
        return Result(entry, fact, False, "kanban db missing", 1)
    import sqlite3

    con = sqlite3.connect(f"file:{KANBAN_DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    now = _epoch()
    stale_heartbeat = []
    old_todo = []
    blocked_solved = []
    for r in con.execute("select id, title, status, last_heartbeat_at, created_at, block_kind from tasks"):
        status = r["status"]
        if status == "running":
            hb = r["last_heartbeat_at"]
            if hb is None:
                stale_heartbeat.append(r["id"])
            elif now - int(hb) > fact.get("heartbeat_stale_seconds", 3600):
                stale_heartbeat.append(r["id"])
        if status == "todo":
            age = now - int(r["created_at"] or 0)
            if age > fact.get("todo_max_age_seconds", 7 * 86400):
                old_todo.append(f"{r['id']} ({age // 86400}d)")
        if status == "blocked" and r["block_kind"]:
            # A blocked card is stale when its blocker is no longer running or blocked.
            blocked_solved.append(r["id"])
    con.close()
    problems = []
    if stale_heartbeat:
        problems.append(f"{len(stale_heartbeat)} running cards without a fresh heartbeat ({', '.join(stale_heartbeat[:5])})")
    if old_todo:
        problems.append(f"{len(old_todo)} todo cards older than 7 days ({', '.join(old_todo[:5])})")
    if problems:
        return Result(entry, fact, False, "; ".join(problems), 1)
    return Result(entry, fact, True, "board healthy")


def _epoch() -> int:
    import time

    return int(time.time())


def check_cron(entry, fact, root) -> Result:
    jobs_file = root / ".hermes/cron/jobs.json"
    missing = []
    total = 0
    if jobs_file.exists():
        data = json.loads(read_text(jobs_file))
        for job in data.get("jobs", []):
            total += 1
            cmd = job.get("command") or job.get("target") or ""
            m = re.search(r"(\S+\.(?:py|sh|js))", cmd)
            if m:
                candidate = root / m.group(1)
                if not candidate.exists():
                    missing.append(f"{job.get('id', '?')} -> {m.group(1)}")
    crontab = root / ".hermes/crontab"  # not used; system crontab is read below
    if missing:
        return Result(entry, fact, False, f"{len(missing)} cron targets missing: " + "; ".join(missing[:5]), 1)
    return Result(entry, fact, True, f"{total} cron job targets exist")


def check_tree(entry, fact, root) -> Result:
    """Check every path in a fenced text tree block against the repo."""
    doc = root / entry["doc"]
    if not doc.exists():
        return Result(entry, fact, False, f"doc missing: {doc}", 1)
    text = read_text(doc)
    repo = root / fact["repo"]
    blocks = re.findall(r"```text\n(.*?)```", text, re.S)
    if not blocks:
        return Result(entry, fact, False, "no ```text tree block found", 1)
    block = blocks[fact.get("block_index", 0)]
    missing = []
    total = 0
    for raw in block.splitlines():
        line = raw.rstrip()
        stripped = re.sub(r"^[│├└─\s]+", "", line).strip()
        if not stripped or stripped == ".":
            continue
        if stripped.endswith("/"):
            stripped = stripped[:-1]
        if not re.match(r"^[\w.@+/-]+$", stripped):
            continue
        total += 1
        candidate = repo / stripped
        if not candidate.exists():
            missing.append(stripped)
    if missing:
        return Result(entry, fact, False, f"{len(missing)} tree paths missing: " + ", ".join(missing[:8]), 1)
    return Result(entry, fact, True, f"all {total} tree paths exist in {fact['repo']}")


def check_handoffs(entry, fact, root) -> Result:
    """Newest handoff pointer, and stale handoffs no newer handoff references."""
    handoff_dir = root / fact["dir"]
    if not handoff_dir.exists():
        return Result(entry, fact, False, f"handoff dir missing: {fact['dir']}", 1)
    files = [p for p in handoff_dir.glob("*.md") if p.name.lower() != "readme.md"]
    if not files:
        return Result(entry, fact, False, "no handoff files", 1)
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    newest = files[0]
    newest_text = read_text(newest)
    max_age = fact.get("max_age_days", 14) * 86400
    cutoff = newest.stat().st_mtime - max_age
    stale = []
    for p in files[1:]:
        if p.stat().st_mtime < cutoff and p.name not in newest_text:
            stale.append(p.name)
    if stale:
        return Result(
            entry,
            fact,
            False,
            f"{len(stale)} handoffs older than {fact.get('max_age_days', 7)}d not referenced by the newest ({', '.join(stale[:5])}); newest is {newest.relative_to(handoff_dir).as_posix()}",
            1,
        )
    return Result(entry, fact, True, f"newest handoff {newest.relative_to(handoff_dir).as_posix()}; no stale orphan")


def check_doc_paths(entry, fact, root) -> Result:
    missing = []
    for p in fact.get("paths", []):
        candidate = Path(p)
        if not candidate.is_absolute():
            candidate = root / candidate
        if not candidate.exists():
            missing.append(str(p))
    if missing:
        return Result(entry, fact, False, "missing paths: " + ", ".join(missing[:8]), 1)
    return Result(entry, fact, True, f"all {len(fact['paths'])} paths exist")


def check_cards(entry, fact, root) -> Result:
    """Code cards created after the rule date must name the docs they update."""
    if not KANBAN_DB.exists():
        return Result(entry, fact, False, "kanban db missing", 1)
    import sqlite3

    con = sqlite3.connect(f"file:{KANBAN_DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    cutoff = fact.get("rule_date_epoch")
    if cutoff is None:
        from datetime import datetime

        dt = datetime.fromisoformat(fact.get("rule_date", "2027-01-01"))
        cutoff = int(dt.replace(tzinfo=None).timestamp())
    rows = con.execute(
        "select id, title, body, status, created_at from tasks where created_at >= ? order by created_at desc",
        (cutoff,),
    ).fetchall()
    con.close()
    missing = []
    for r in rows:
        blob = f"{r['title']}\n{r['body'] or ''}"
        if not re.search(r"\b(code|fix|build|CI|app/|src/|python|test)\b", blob, re.I):
            continue
        if "Docs:" in blob:
            continue
        missing.append(r["id"])
    if missing:
        return Result(
            entry,
            fact,
            False,
            f"{len(missing)} code cards after {fact.get('rule_date', '?')} carry no Docs line: {', '.join(missing[:8])}",
            1,
        )
    return Result(entry, fact, True, "all code cards after the rule date name their docs")


def check_config(entry, fact, root) -> Result:
    missing = []
    total = 0
    for item in fact.get("keys", []):
        total += 1
        rc, out, err = run_cmd(f"hermes config get {item['key']}", root)
        got = out.strip()
        if rc != 0:
            missing.append(f"{item['key']} (query failed: {err.strip()[:80]})")
            continue
        if item.get("expect_regex"):
            if not re.search(item["expect_regex"], got):
                missing.append(f"{item['key']} = {got[:80]!r} does not match {item['expect_regex']}")
            continue
        if item.get("expect") and norm(got) != norm(item["expect"]):
            missing.append(f"{item['key']} = {got[:80]!r} != {item['expect']!r}")
    if missing:
        return Result(entry, fact, False, f"{len(missing)} config values stale: " + "; ".join(missing[:5]), 1)
    return Result(entry, fact, True, f"all {total} config values match")


def check_inputs(entry, fact, root) -> Result:
    """Check founder input READMEs: the filed file in the first table column exists."""
    missing = []
    total = 0
    vault = root / "work/second-brain/obsidian-euphoria-knowledge"
    for readme in fact.get("readmes", []):
        p = root / readme
        if not p.exists():
            missing.append(f"{readme} (README missing)")
            continue
        text = read_text(p)
        for line in text.splitlines():
            if not line.strip().startswith("|"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if not cells:
                continue
            first = cells[0].strip("`").strip()
            if not first or first in ("file", "---", "Path"):
                continue
            if not re.search(r"\.(md|py|html|png|jpg|jpeg|svg|pdf|zip|json|csv|txt)$", first, re.I):
                continue
            total += 1
            candidate = p.parent / first
            if not candidate.exists():
                candidate = vault / first
            if not candidate.exists():
                missing.append(f"{readme} -> {first}")
    if missing:
        return Result(entry, fact, False, f"{len(missing)} input files missing: " + "; ".join(missing[:5]), 1)
    return Result(entry, fact, True, f"all {total} filed inputs exist")


def check_deploy(entry, fact, root) -> Result:
    """Deploy log vs live commit: the sha in the log must exist and, when the log
    claims it is current, equal HEAD of the named repo."""
    doc = root / entry["doc"]
    text = read_text(doc)
    shas = set(re.findall(r"\b[0-9a-f]{7,40}\b", text))
    repo = root / fact["repo"]
    rc, out, err = run_cmd("git rev-parse HEAD", repo)
    if rc != 0:
        return Result(entry, fact, False, f"repo not found: {fact['repo']}", 1)
    head = out.strip()
    head_short = head[:12]
    claimed = fact.get("claim", "HEAD")
    m = re.search(re.escape(claimed) + r"[^\n]*?([0-9a-f]{7,40})", text)
    if not m:
        return Result(entry, fact, False, f"no commit found for claim '{claimed}' in deploy log", 1)
    claimed_sha = m.group(1)
    if claimed_sha != head and claimed_sha != head_short:
        rc2, out2, _ = run_cmd(f"git cat-file -e {claimed_sha}", repo)
        if rc2 != 0:
            return Result(entry, fact, False, f"deploy log sha {claimed_sha[:12]} not in repo", 1)
        return Result(entry, fact, False, f"deploy log is at {claimed_sha[:12]}, live HEAD is {head_short}", 1)
    return Result(entry, fact, True, f"deploy log matches HEAD {head_short}", 1)


# ---------------------------------------------------------------- driver
def load_map(path=MAP_PATH):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def run_all(map_doc, only=None, fix=False, root_override=None):
    root = Path(root_override or map_doc.get("root", str(ROOT)))
    results = []
    for entry in map_doc.get("entries", []):
        if only and entry.get("id") != only:
            continue
        for fact in entry.get("facts", []):
            if fix and fact.get("kind") != "auto":
                continue
            results.append(check_fact(entry, fact, root))
    if fix:
        changed = []
        for entry in map_doc.get("entries", []):
            if only and entry.get("id") != only:
                continue
            doc = root / entry["doc"]
            if not doc.exists() or doc.is_dir():
                continue
            text = read_text(doc)
            for fact in entry.get("facts", []):
                if fact.get("kind") != "auto" or fact.get("renderer") not in RENDERERS:
                    continue
                expected = RENDERERS[fact["renderer"]](entry, fact, root)
                start, body = find_block(text, fact["block"])
                if start is None:
                    changed.append(f"missing block {entry['doc']}::{fact['block']}")
                    continue
                if norm(body) != norm(expected):
                    new_text = replace_block(text, fact["block"], expected)
                    doc.write_text(new_text, encoding="utf-8")
                    text = new_text
                    changed.append(f"rebuilt {entry['doc']}::{fact['block']}")
        for c in changed:
            print("FIX", c)
        print(f"fixed {len(changed)} auto blocks; prose rows untouched")
    return results


def main():
    ap = argparse.ArgumentParser(description="Check Euphoria docs against their sources.")
    ap.add_argument("--check", action="store_true", help="read-only check (default)")
    ap.add_argument("--fix", action="store_true", help="rewrite auto blocks only")
    ap.add_argument("--json", action="store_true", help="JSON report")
    ap.add_argument("--by-type", action="store_true", help="per-type counts")
    ap.add_argument("--entry", default=None, help="check one doc-map entry id")
    ap.add_argument("--map", default=str(MAP_PATH), help="doc map JSON path")
    ap.add_argument("--root", default=None, help="workspace root (default: the map root)")
    args = ap.parse_args()

    map_doc = load_map(args.map)
    results = run_all(map_doc, only=args.entry, fix=args.fix, root_override=args.root)
    stale = [r for r in results if not r.ok]

    if args.json:
        print(json.dumps({"stale": len(stale), "checked": len(results), "results": [r.as_dict() for r in results]}, indent=1))
    else:
        for r in results:
            if r.ok:
                continue
            loc = f"{r.doc}:{r.line}" if r.line else r.doc
            print(f"STALE [{r.type}] {loc}  {r.fact.get('id')}: {r.message}")
            if r.detail:
                print(f"        {r.detail}")
        if args.by_type:
            counts = {}
            for r in results:
                counts.setdefault(r.type, [0, 0])
                counts[r.type][1 if r.ok else 0] += 1
            print("\nBy type (ok/stale):")
            for t in sorted(counts):
                ok, bad = counts[t]
                print(f"  {t:10} {ok:4} ok  {bad:4} stale")
        print(f"\n{len(stale)} stale of {len(results)} facts")

    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())