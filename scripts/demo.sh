#!/usr/bin/env bash
# The repeatable demonstration: one command runs the CFO fleet on the expansion
# question, records the run to disk and prints the Director's review link.
#
#   scripts/demo.sh                    run the fleet, keep the run, print the link
#   scripts/demo.sh --run-id my-demo   name the run directory yourself
#   scripts/demo.sh --serve            also serve the review screen on --port
#   scripts/demo.sh --compare A B      compare two recorded runs, figure by figure
#
# The demo does not script the answer. A real Hermes session is the CFO lead:
# it defines the graph in fleet/expansion-dag.json with omh_dag, dispatches each
# specialist with delegate_task, settles every node from its handoff, and the
# deterministic scenario code then recomputes every figure and stops at the
# Director's decision. DEMO.md states what the machine has to provide.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"

MODE="run"
RUN_ID=""
SERVE=0
CHECK=0
PORT="8123"
LEAD_MODEL="${DEMO_MODEL:-}"
LEAD_PROVIDER="${DEMO_PROVIDER:-}"
LEAD_TIMEOUT="${DEMO_TIMEOUT:-3600}"

say() { printf '%s\n' "$*"; }
die() { printf 'demo: %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'USAGE'
scripts/demo.sh: run the CashFlow expansion decision twice-reproducible demo.

  scripts/demo.sh [--run-id NAME] [--serve] [--port N] [--model M] [--provider P]
  scripts/demo.sh --compare RUN_A RUN_B

  --run-id NAME   run directory name (default demo-<UTC stamp>)
  --serve         start the review screen after the run and print its link
  --check         preflight only: say whether this machine can run the demo
  --port N        port for --serve (default 8123)
  --model M       model for the lead session (default: the profile's model)
  --provider P    provider for the lead session (default: the profile's)
  --compare       compare two recorded runs: their figures and structure must
                  match, their prose is allowed to differ
USAGE
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --run-id) RUN_ID="${2:?--run-id needs a value}"; shift 2 ;;
    --compare) [ "$#" -ge 3 ] || die "--compare needs two run ids or artefact paths"
               MODE="compare"; CMP_A="$2"; CMP_B="$3"; shift 3 ;;
    --serve) SERVE=1; shift ;;
    --check) CHECK=1; shift ;;
    --port) PORT="${2:?--port needs a value}"; shift 2 ;;
    --model) LEAD_MODEL="${2:?--model needs a value}"; shift 2 ;;
    --provider) LEAD_PROVIDER="${2:?--provider needs a value}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown argument: $1 (try --help)" ;;
  esac
done

# --------------------------------------------------------------------------- #
# compare mode: two recorded runs, figures and structure equal, prose free
# --------------------------------------------------------------------------- #
resolve_artefact() {
  local want="$1"
  local path
  if [ -f "$want" ]; then printf '%s\n' "$want"; return 0; fi
  path="$ROOT/fleet/scenarios/expansion/out/$want/artefact.json"
  if [ -f "$path" ]; then printf '%s\n' "$path"; return 0; fi
  path="$ROOT/.omh/runtime/runs/$want/artefact.json"
  if [ -f "$path" ]; then printf '%s\n' "$path"; return 0; fi
  return 1
}

if [ "$MODE" = "compare" ]; then
  A=$(resolve_artefact "$CMP_A") || die "no artefact for $CMP_A (pass a run id or an artefact path)"
  B=$(resolve_artefact "$CMP_B") || die "no artefact for $CMP_B (pass a run id or an artefact path)"
  say "compare A  $A"
  say "compare B  $B"
  python3 - "$A" "$B" <<'PY'
import json, sys

path_a, path_b = sys.argv[1], sys.argv[2]
a = json.load(open(path_a, encoding="utf-8"))
b = json.load(open(path_b, encoding="utf-8"))
problems = []

def figures(doc):
    return {
        item["key"]: (str(item["value"]), item.get("unit"),
                      tuple(sorted(item.get("source_id") or [])))
        for item in doc.get("figures") or []
    }

def forecast_numbers(doc):
    out = {}
    for name, row in (doc.get("forecasts") or {}).items():
        for field, value in row.items():
            if field in ("scenario", "verdict"):
                continue
            if not isinstance(value, (dict, list)):
                out[f"{name}.{field}"] = str(value)
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    if isinstance(item, dict):
                        for key, inner in item.items():
                            if not isinstance(inner, (dict, list)):
                                out[f"{name}.{field}[{index}].{key}"] = str(inner)
                    else:
                        out[f"{name}.{field}[{index}]"] = str(item)
    return out

def structure_paths(value, prefix=""):
    paths = set()
    if isinstance(value, dict):
        for key, item in value.items():
            here = f"{prefix}.{key}" if prefix else str(key)
            paths.add(here)
            paths |= structure_paths(item, here)
    elif isinstance(value, list):
        for item in value:
            paths |= structure_paths(item, prefix + "[]")
    return paths

fig_a, fig_b = figures(a), figures(b)
if set(fig_a) != set(fig_b):
    problems.append(f"figure keys differ: only A {sorted(set(fig_a) - set(fig_b))[:5]}, only B {sorted(set(fig_b) - set(fig_a))[:5]}")
mismatched = [key for key in sorted(set(fig_a) & set(fig_b)) if fig_a[key] != fig_b[key]]
problems.extend(f"figure {key}: A {fig_a[key]} B {fig_b[key]}" for key in mismatched[:10])
print(f"figures compared {len(set(fig_a) | set(fig_b))}, mismatches {len(mismatched)}")

num_a, num_b = forecast_numbers(a), forecast_numbers(b)
num_bad = [key for key in sorted(set(num_a) | set(num_b)) if num_a.get(key) != num_b.get(key)]
problems.extend(f"forecast {key}: A {num_a.get(key)} B {num_b.get(key)}" for key in num_bad[:10])
print(f"forecast numbers compared {len(set(num_a) | set(num_b))}, mismatches {len(num_bad)}")

def verdicts(doc):
    rows = (doc.get("verification") or {}).get("verdicts") or []
    return {row.get("node"): (row.get("verdict"), row.get("area"), row.get("checks")) for row in rows}

ver_a, ver_b = verdicts(a), verdicts(b)
ver_bad = [node for node in sorted(set(ver_a) | set(ver_b)) if ver_a.get(node) != ver_b.get(node)]
problems.extend(f"verdict {node}: A {ver_a.get(node)} B {ver_b.get(node)}" for node in ver_bad)
print(f"verification verdicts compared {len(set(ver_a) | set(ver_b))}, failed {len(ver_bad)}")

actuals = {
    "expansion.verdict": (a.get("expansion_result") or {}).get("verdict"),
    "expansion.tightest_case": (a.get("expansion_result") or {}).get("tightest_scenario"),
    "expansion.tightest_headroom": (a.get("expansion_result") or {}).get("tightest_headroom"),
    "verification.accepted": (a.get("verification") or {}).get("accepted"),
    "verification.aggregate": (a.get("verification") or {}).get("aggregate"),
    "verification.gate": (a.get("verification") or {}).get("gate"),
    "verification.mismatches": (a.get("verification") or {}).get("mismatches"),
    "recommendation.option": (a.get("recommendation") or {}).get("option_id"),
    "recommendation.gate_node": (a.get("recommendation") or {}).get("gate_node"),
    "recommendation.verified": (a.get("recommendation") or {}).get("verified"),
    "decision.status": (a.get("decision_point") or {}).get("status"),
}
expected = {
    "expansion.verdict": (b.get("expansion_result") or {}).get("verdict"),
    "expansion.tightest_case": (b.get("expansion_result") or {}).get("tightest_scenario"),
    "expansion.tightest_headroom": (b.get("expansion_result") or {}).get("tightest_headroom"),
    "verification.accepted": (b.get("verification") or {}).get("accepted"),
    "verification.aggregate": (b.get("verification") or {}).get("aggregate"),
    "verification.gate": (b.get("verification") or {}).get("gate"),
    "verification.mismatches": (b.get("verification") or {}).get("mismatches"),
    "recommendation.option": (b.get("recommendation") or {}).get("option_id"),
    "recommendation.gate_node": (b.get("recommendation") or {}).get("gate_node"),
    "recommendation.verified": (b.get("recommendation") or {}).get("verified"),
    "decision.status": (b.get("decision_point") or {}).get("status"),
}
for key in actuals:
    if actuals[key] != expected[key]:
        problems.append(f"{key}: A {actuals[key]!r} B {expected[key]!r}")
    else:
        print(f"{key}: {actuals[key]}")

paths_a, paths_b = structure_paths(a), structure_paths(b)
only_a = sorted(paths_a - paths_b)[:10]
only_b = sorted(paths_b - paths_a)[:10]
if only_a or only_b:
    problems.append(f"structure differs: only A {only_a}, only B {only_b}")
print(f"structure paths compared {len(paths_a | paths_b)}, only A {len(paths_a - paths_b)}, only B {len(paths_b - paths_a)}")

if problems:
    print("")
    for problem in problems:
        print(f"MISMATCH {problem}")
    print("RESULT FAIL")
    sys.exit(1)
print("RESULT PASS: the same figures from two separate runs, prose not compared")
PY
  exit $?
fi

# --------------------------------------------------------------------------- #
# run mode: preflight, dispatch, collect, decide, print the link
# --------------------------------------------------------------------------- #
command -v python3 >/dev/null || die "python3 is required (see DEMO.md)"
command -v hermes >/dev/null || die "hermes is required, see DEMO.md"
command -v omh >/dev/null || die "the OMH plugin is required, see DEMO.md"

python3 fleet/validate_dag.py >/dev/null || die "fleet/expansion-dag.json does not validate: python3 fleet/validate_dag.py"
python3 tests/check_readme_paths.py >/dev/null || die "the README path check fails: python3 tests/check_readme_paths.py"

NODE_COUNT=$(python3 -c 'import json; print(len(json.load(open("fleet/expansion-dag.json"))["nodes"]))')

SURFACE=$(python3 - <<'PY'
import json, os, subprocess
omh_home = os.path.expanduser("~/.omh")
hermes_home = os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes")
try:
    out = subprocess.run(["omh", "status", "--json"], capture_output=True, text=True, timeout=30)
    start = out.stdout.find("{")
    if start >= 0:
        data = json.loads(out.stdout[start:])
        omh_home = data.get("omh_home") or omh_home
        if not os.environ.get("HERMES_HOME"):
            hermes_home = data.get("hermes_home") or hermes_home
except Exception:
    pass
print(f"OMH_HOME={omh_home}")
print(f"HERMES_HOME={hermes_home}")
PY
)
while IFS='=' read -r key value; do
  if [ -n "$key" ]; then export "$key=$value"; fi
done <<< "$SURFACE"

if ! python3 - "${HERMES_HOME:-$HOME/.hermes}/config.yaml" "$NODE_COUNT" <<'PY'
import sys
from pathlib import Path
path, nodes = Path(sys.argv[1]), int(sys.argv[2])
cap = 2
if path.exists():
    text = path.read_text(encoding="utf-8")
    try:
        import yaml
        cfg = yaml.safe_load(text) or {}
        cap = (cfg.get("delegation") or {}).get("oneshot_max_children", 2)
    except Exception:
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("oneshot_max_children:"):
                cap = int(stripped.split(":", 1)[1].strip())
if cap != 0 and cap < nodes:
    print(f"delegation.oneshot_max_children is {cap} in {path}", file=sys.stderr)
    print(f"a headless lead can spawn at most {cap} children and this graph has {nodes} nodes", file=sys.stderr)
    print("set delegation.oneshot_max_children: 0 there (0 means no cap) and run the demo again", file=sys.stderr)
    sys.exit(3)
PY
then
  die "the delegation budget in ${HERMES_HOME:-$HOME/.hermes}/config.yaml is too small for this graph; see the lines above and DEMO.md"
fi

if [ "$CHECK" -eq 1 ]; then
  say "preflight PASS: hermes, omh, the graph, the README paths and the delegation budget are all ready"
  say "graph   fleet/expansion-dag.json, $NODE_COUNT nodes"
  say "omh     $OMH_HOME"
  say "hermes  $HERMES_HOME"
  exit 0
fi

RUN_ID="${RUN_ID:-demo-$(date -u +%Y%m%dT%H%M%SZ)}"
DAG_RUN="expansion-$(printf '%s' "$RUN_ID" | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9-' '-')"
DEMO_DIR="$ROOT/.omh/runtime/demo/$RUN_ID"
LOG="$DEMO_DIR/lead.log"

# One run at a time in one tree. Two demos share the outbox files, the graph
# name and the collector's view of the session store, so a second one started
# while the first is in flight would corrupt both. The lock is a directory, so
# taking it is atomic; a lock left by a dead process is reclaimed.
LOCK="$ROOT/.omh/runtime/demo/.run-lock"
mkdir -p "$(dirname "$LOCK")" 2>/dev/null || die "cannot create $ROOT/.omh/runtime/demo"
if ! mkdir "$LOCK" 2>/dev/null; then
  OTHER=$(cat "$LOCK/pid" 2>/dev/null || true)
  if [ -n "$OTHER" ] && kill -0 "$OTHER" 2>/dev/null; then
    die "another demo run is in flight (pid $OTHER, run $(cat "$LOCK/run-id" 2>/dev/null)): wait for it, or stop that process, then run again"
  fi
  rm -f "$LOCK/pid" "$LOCK/run-id"
  rmdir "$LOCK" 2>/dev/null || true
  mkdir "$LOCK" 2>/dev/null || die "cannot take the demo lock at $LOCK"
fi
printf '%s\n' "$$" > "$LOCK/pid"
printf '%s\n' "$RUN_ID" > "$LOCK/run-id"
release_lock() { rm -f "$LOCK/pid" "$LOCK/run-id"; rmdir "$LOCK" 2>/dev/null || true; }
trap release_lock EXIT

mkdir -p "$DEMO_DIR"

HEAD_BEFORE=""
if git -C "$ROOT" rev-parse --git-dir >/dev/null 2>&1; then
  HEAD_BEFORE=$(git -C "$ROOT" rev-parse HEAD)
fi

say "run id    $RUN_ID"
say "graph     fleet/expansion-dag.json, $NODE_COUNT nodes"
say "lead log  $LOG"
say "dispatching, this takes as long as $NODE_COUNT specialist children take"

START_EPOCH=$(python3 -c 'import time; print(time.time())')

LEAD_PROMPT=$(cat <<LEAD
You are the CFO Lead for one demonstration run of the CashFlowEngine AI fleet inside $ROOT.

Do exactly this, in order, with tools. You never compute a financial figure yourself and you never write a fleet output file yourself.

1. Read $ROOT/fleet/expansion-dag.json with read_file. It holds the goal, goal_checks and $NODE_COUNT nodes.
2. Call omh_dag with action=define, run="${DAG_RUN}", name="CashFlow expansion decision", goal set to the graph goal verbatim, and nodes set to every entry of the graph's nodes array. For each node pass id, label, category, prompt, depends_on, write_scope and role exactly as the file holds them, and omit the output and layer fields. If define refuses, read the refusal, fix exactly what it names and call define again.
3. Then repeat this loop until omh_dag action=status run="${DAG_RUN}" reports every node settled and no node running:
   a. Call omh_dag with action=ready, run="${DAG_RUN}". It returns the work the run can start now; each call is one node's dispatch, and its task goal starts with a [dag:${DAG_RUN}/<node>] marker.
   b. Dispatch every call it returned, in this same turn, and none of them twice: one delegate_task call per omh_dag call, passing the tasks exactly as omh_dag returned them (same goal text, same context, same marker, same number of tasks). A hand-out is never skipped, split, merged or reworded. In this session delegate_task returns the children's results inside the call.
   c. After those calls return, settle every node that just returned: read its handoff file that omh_dag names and its output file (the fleet/outbox path in its dispatch), then call omh_dag action=settle run="${DAG_RUN}" node=<id>. Accepted only when the output file loads as JSON, its figures equal the output of the node's VERIFY command and its interpretation has three bullets; otherwise failed with the reason in one line. Settle a node only when its child returned in this turn: the outbox files may exist from an earlier run, and one left there is not evidence for this run.
   d. Then go back to step a.
   e. A failed node may be repaired once with omh_dag action=repair node=<the failed node id>; dispatch what repair returns exactly as in step b and settle it as in step c. A second failure stops the loop: report it and print the final line with the failure counts.
4. Call omh_dag action=status run="${DAG_RUN}" one last time.
5. Print one final line, after any other text, exactly in this shape with the counts from that status call:
DEMO_LEAD_RUN run=${DAG_RUN} settled=<n> accepted=<n> failed=<n> blocked=<n> escalated=<n>

Rules: every specialist runs as a real delegate_task child; never mark a node accepted without reading its output file; never run git add, git commit or git checkout; write no file yourself except inside the run's own handoff folder; do not settle a node the graph does not name.
LEAD
)

# The lead is a plain session, never a board worker: the demo may itself be
# started from inside one, and an inherited board task would change its rules.
unset HERMES_KANBAN_TASK_ID HERMES_KANBAN_WORKSPACE HERMES_KANBAN_DB \
      HERMES_KANBAN_BOARD HERMES_KANBAN_CLAIM_TTL_SECONDS \
      HERMES_KANBAN_WORKSPACES_ROOT HERMES_DELEGATED_CHILD_CONTEXT \
      HERMES_SUPERVISED_CHILD 2>/dev/null || true

set +e
timeout "$LEAD_TIMEOUT" hermes -z "$LEAD_PROMPT" --in "$ROOT" \
  ${LEAD_MODEL:+--model "$LEAD_MODEL"} ${LEAD_PROVIDER:+--provider "$LEAD_PROVIDER"} \
  2>&1 | tee "$LOG"
LEAD_STATUS=${PIPESTATUS[0]}
set -e
if [ "$LEAD_STATUS" -ne 0 ]; then
  say "the lead session exited $LEAD_STATUS, judging what it left on disk"
fi

RESOLVED=$(python3 - "$OMH_HOME" "$HERMES_HOME" "$START_EPOCH" "$DAG_RUN" <<'PY'
import glob, json, os, shlex, sqlite3, sys

omh_home, hermes_home, start, dag_run = sys.argv[1], sys.argv[2], float(sys.argv[3]), sys.argv[4]
ledgers = []
for path in glob.glob(os.path.join(omh_home, "runtime", "delegation", "*.json")):
    try:
        stat = os.stat(path)
        if stat.st_mtime < start - 2:
            continue
        data = json.load(open(path, encoding="utf-8"))
    except Exception:
        continue
    runs = {(child.get("dag") or {}).get("run") for child in data.get("children") or []}
    if dag_run in runs:
        ledgers.append((stat.st_mtime, path, data.get("session_id") or ""))
if not ledgers:
    print("LEDGER=")
    print("LEAD_SESSION=")
    print("STATE_DB=")
    sys.exit(0)
ledgers.sort()
_, ledger, lead = ledgers[-1]
state_db = ""
candidates = [os.path.join(hermes_home, "state.db")] + glob.glob(os.path.join(hermes_home, "profiles", "*", "state.db"))
for db in candidates:
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        hit = con.execute("select count(*) from messages where session_id=?", (lead,)).fetchone()[0]
        con.close()
        if hit:
            state_db = db
            break
    except Exception:
        continue
print(f"LEDGER={shlex.quote(ledger)}")
print(f"LEAD_SESSION={shlex.quote(lead)}")
print(f"STATE_DB={shlex.quote(state_db or os.path.join(hermes_home, 'state.db'))}")
PY
)
eval "$RESOLVED"
[ -n "${LEDGER:-}" ] || die "the lead dispatched no child, so no OMH delegation ledger was written after $RUN_ID started: read $LOG"

RUN_DIR="$ROOT/.omh/runtime/runs/$RUN_ID"
OUT_DIR="$ROOT/fleet/scenarios/expansion/out/$RUN_ID"

# Each run keeps its own audit trail. The decision point check asserts that no
# workflow ran before the Director decided, so it must read this run's trail and
# not one a previous run, or an earlier review test, already wrote to.
export CASHFLOW_AUDIT_FILE="$DEMO_DIR/audit.jsonl"
: > "$CASHFLOW_AUDIT_FILE"

python3 fleet/collect_delegation.py --run-id "$RUN_ID" --run "$DAG_RUN" \
  --state-db "$STATE_DB" --ledger "$LEDGER" | tee "$DEMO_DIR/collect.txt"
python3 fleet/verify_run.py "$RUN_DIR" | tee "$DEMO_DIR/verify-run.txt"
python3 fleet/scenarios/expansion/run.py --run-id "$RUN_ID" --out "$OUT_DIR" | tee "$DEMO_DIR/transcript.txt"
python3 fleet/scenarios/expansion/verify_scenario.py --artifact "$OUT_DIR/artefact.json" | tee "$DEMO_DIR/verify-scenario.txt"

cp "$OUT_DIR/transcript.txt" "$RUN_DIR/transcript.txt"
cp "$OUT_DIR/artefact.json" "$RUN_DIR/artefact.json"
cp "$DEMO_DIR/verify-scenario.txt" "$RUN_DIR/scenario-validation.txt"

NODES=$(python3 - "$OMH_HOME" "$START_EPOCH" "$DAG_RUN" <<'PY'
import glob, json, os, sys

omh_home, start, dag_run = sys.argv[1], float(sys.argv[2]), sys.argv[3]
paths = glob.glob(os.path.join(omh_home, "runtime", "dag", "*", f"{dag_run}.json"))
for path in sorted(paths, key=os.path.getmtime, reverse=True):
    try:
        stat = os.stat(path)
        data = json.load(open(path, encoding="utf-8"))
    except Exception:
        continue
    handed = [attempt.get("handed_out_at", 0)
              for node in data.get("nodes") or []
              for attempt in (node.get("attempts") or [])]
    if stat.st_mtime < start - 2 or not any(value >= start - 2 for value in handed):
        continue
    counts = {"settled": 0, "accepted": 0, "failed": 0, "blocked": 0, "escalated": 0}
    lines = []
    for node in data.get("nodes") or []:
        attempts = node.get("attempts") or []
        outcome = attempts[-1].get("outcome") if attempts else "unsettled"
        lines.append(f"{node.get('id')} {outcome}")
        if outcome in counts:
            counts[outcome] += 1
            counts["settled"] += 1
    print(" ".join(f"{key}={value}" for key, value in counts.items()))
    print("\n".join(lines))
    sys.exit(0)
print("settled=0 accepted=0 failed=0 blocked=0 escalated=0")
PY
)
printf '%s\n' "$NODES" > "$DEMO_DIR/nodes.txt"
say "nodes     $(printf '%s\n' "$NODES" | head -1)"

# The demo refuses to print a decision the recorded run cannot explain: the
# gate reads the collected run, the settle outcomes and the scenario's own
# validation, and exits nonzero on a blocked node, a child that did not
# complete, a missing node output or a missing transcript.
python3 fleet/demo_gate.py --run-id "$RUN_ID" | tee "$DEMO_DIR/gate.txt"

ART_SHA=$(sha256sum "$OUT_DIR/artefact.json" | cut -d' ' -f1)
FIGURES=$(python3 -c "import json,sys; print(len(json.load(open(sys.argv[1]))['figures']))" "$OUT_DIR/artefact.json")

HEAD_AFTER=""
if [ -n "$HEAD_BEFORE" ]; then
  HEAD_AFTER=$(git -C "$ROOT" rev-parse HEAD)
  [ "$HEAD_AFTER" = "$HEAD_BEFORE" ] || die "a child moved the commit ($HEAD_BEFORE to $HEAD_AFTER); the demo never commits"
fi

python3 - "$DEMO_DIR" "$RUN_ID" "$DAG_RUN" "$LEDGER" "$STATE_DB" "$LEAD_SESSION" "$ART_SHA" "$FIGURES" \
  "$OUT_DIR/artefact.json" "$OUT_DIR/transcript.txt" "$RUN_DIR" "$PORT" "$NODES" <<'PY'
import json, os, sys

(demo_dir, run_id, dag_run, ledger, state_db, lead, sha, figures, artefact, transcript, run_dir, port, nodes) = sys.argv[1:]
summary = {
    "schema": "cashflow_demo_run/v1",
    "run_id": run_id,
    "dag_run": dag_run,
    "run_dir": run_dir,
    "artefact": artefact,
    "artefact_sha256": sha,
    "figures": int(figures),
    "transcript": transcript,
    "review_url": f"http://127.0.0.1:{port}/review/expansion-director",
    "serve_command": f"python3 src/cashflow/web/app.py --port {port}",
    "ledger": ledger,
    "leader_session": lead,
    "state_db": state_db,
    "nodes": nodes.splitlines(),
}
with open(os.path.join(demo_dir, "run.json"), "w", encoding="utf-8") as handle:
    json.dump(summary, handle, indent=2, sort_keys=True)
    handle.write("\n")
PY

REVIEW_URL="http://127.0.0.1:$PORT/review/expansion-director"
if [ "$SERVE" -eq 1 ]; then
  python3 src/cashflow/web/app.py --port "$PORT" > "$DEMO_DIR/server.log" 2>&1 &
  SERVER_PID=$!
  echo "$SERVER_PID" > "$DEMO_DIR/server.pid"
  for _ in $(seq 1 40); do
    if python3 - "$PORT" <<'PY' >/dev/null 2>&1
import sys, urllib.request
urllib.request.urlopen(f"http://127.0.0.1:{sys.argv[1]}/login", timeout=2).read()
PY
    then
      break
    fi
    sleep 0.5
  done
  say "serving   pid $SERVER_PID, log $DEMO_DIR/server.log"
fi

say ""
say "run id      $RUN_ID"
say "run dir     $RUN_DIR"
say "transcript  $OUT_DIR/transcript.txt"
say "artefact    $OUT_DIR/artefact.json, $FIGURES figures, sha256 $ART_SHA"
say "review      $REVIEW_URL"
if [ "$SERVE" -eq 0 ]; then
  say "serve it    python3 src/cashflow/web/app.py --port $PORT"
fi
say "record      $DEMO_DIR"
