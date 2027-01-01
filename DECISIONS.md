# Qafloor finish 2027-01-01, lane B decisions

Base: `qf-finish-20270101` at `1ed0636`, cut from the app repo main line plus the local FP commits. Nothing pushed, nothing deployed.

## What lane B adds
- `src/cashflow/web/sandbox.py`: the Northflank lifecycle for project `qafloor-sandboxes` only. One sandbox, one service, one ReadWriteOnce nvme volume, no published port, localhost-only inside. The pinned Hermes digest is the one the spike proved. The lane A template is loaded from `qa-sandbox-template/` and its allow-list is enforced before any create.
- `src/cashflow/web/app.py`: three director-only JSON routes, `/api/sandbox/status`, `/api/sandbox/create`, `/api/sandbox/wipe`. The hire flow (lane F) calls them; this card owns the file.
- `tests/qa_sandbox/test_sandbox.py`: 17 tests with a fake Northflank client. No real API call in unit tests.
- `scripts/qf_sandbox_evidence.py`: the real run. Two test copies, create, pause, prove, resume, prove, list, wipe, prove 404, project back to 0 services and 0 volumes.

## Decisions
1. The API body is the shape the spike proved: `POST /projects/{project}/volumes` with `spec.storageClassName=nvme`, `storageSize` in MB, `accessMode=ReadWriteOnce`, and `POST /projects/{project}/services/deployment`. The template is not a top-level API key; it is the manager record and the create options, so the platform does not reject unknown fields.
2. The cap counts sandboxes (services), not services plus volumes. The card says at most 12 sandboxes. Each sandbox carries one volume.
3. The wipe gate is in `SandboxManager.wipe`: a live hire is refused, a missing end date is refused, and only `is_demo` or an ended date proceeds. The app data wiper calls the tenant store's own expiry, which writes the deletion receipt.
4. The shared rules file is `qa-sandbox-template/SANDBOX-RULES.md`. `AGENTS.md` is a protected founder instruction file and was not written by a worker. Lane A must either have the founder write it in a live turn or point `build_team.py` at `SANDBOX-RULES.md`. Until then the template build refuses rather than invent a file.
5. The evidence run uses `sleep infinity` as the container command, the shape the spike proved reaches ready. The template travels in the manager record and the create options. The real team boot inside the sandbox is lane A/F; this card proves the lifecycle, the isolation and the wipe, not the agent boot.

## Measured by the real run (2027-01-01T19:18Z)
Create A birth 24.868 s (wall 25.195), B 19.928 s (20.225), pause 0.686 s, resume 8.235 s, list 2/2, wipe A receipt rcpt_606c4393beb84fd1 with service and volume 404, wipe B receipt rcpt_57f464d564b74e96 with 404/404, after wipe 0/0. Two test copies only; no customer hire. 1 GB reached ready and completed the cycle twice, so 1 GB is the choice for the lifecycle; 2 GB was not used. The agent team boot inside the sandbox is lane A/F and is not proven by this run. Raw output and the wipe proof are in work/ops/qafloor-finish-2027-01-01/evidence/lane-b/.

## Not done here
- The judge login flow and the 24-hour reaper are in the manager (`reserve`, `reap`) but the website screen that calls them is lane F.
- No push, no deploy, no Northflank change outside `qafloor-sandboxes`.