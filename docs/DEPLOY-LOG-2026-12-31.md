# Deploy log — Qafloor beta portal restore, 2026-12-31

Written: 2026-12-31 19:27 +03 (16:27 UTC)

## Incident

From 18:51 +03 (15:51 UTC) every path on
https://web--qafloor-beta-portal--7kbbg2g652k6.code.run returned HTTP 503
with the body `no healthy upstream` (istio-envoy). The platform reported no
healthy instance. `/`, `/health`, `/ready`, `/login`, `/terms`,
`/admin/invites` and `/history` were all 503.

## Cause

Two independent startup defects, both proven by building and running the image:

1. The Dockerfile set `HOST=0.0.0.0` but never `CASHFLOW_ALLOW_NON_LOCAL=1`.
   The app refuses a non-loopback bind without that flag
   (`_check_origin_bind_address` in `src/cashflow/web/app.py`), so the process
   exited during startup. Container log:
   `ValueError: Refusing to bind non-loopback address 0.0.0.0; set
   CASHFLOW_ALLOW_NON_LOCAL=1 to opt-in.` A platform with no running container
   answers every route with 503 `no healthy upstream`.

2. `main` did not contain `src/cashflow/preflight.py`, which `web/app.py`
   imports at module load and which serves `/preflight/upload` and
   `/preflight/template.csv`. A build from `main` died with
   `ImportError: cannot import name 'preflight' from 'cashflow'`.

Running the app on 127.0.0.1 worked, which is why the outage looked like a
platform fault rather than a startup crash.

## Change

- `Dockerfile`: set `CASHFLOW_ALLOW_NON_LOCAL=1` in the image.
- `main`: add `src/cashflow/preflight.py` (the module the web app imports).
- `main`: add a CI job that builds the image, starts it and probes `/`,
  `/health`, `/ready`, `/login`, `/terms`, and checks `/admin/invites` and
  `/history` stay 401, so an image that cannot start fails before deploy.
- `main`: list the new module in the README structure tree (CI path check).

Commits on `main`:

- `606b38c` qafloor: add the preflight module the web app imports
- `9db5f91` fix: start the container by opting into a non-loopback bind
- `a7c0ffe` docs: list the preflight module in the README structure tree

The two commits the card named as unpushed (`bda47c7`, `3100f24`) were already
on `origin/qafloor-prod-2026-12-29`; that branch was up to date when this
started.

Deployed commit: `a7c0ffe` (main), which contains `7b1d0b1` (the `/health`
liveness split) and the two fixes above.

## Verification (live, after redeploy)

Time: 2026-12-31 19:27 +03

| Path | Code |
|---|---|
| `/` | 200 — React landing, title "Qafloor — AI finance control", 14348 bytes |
| `/health` | 200 `ok` |
| `/ready` | 200 `ok` |
| `/login` | 200 |
| `/terms` | 200 |
| `/privacy` | 200 |
| `/admin/invites` | 401 (auth required, boundary closed) |
| `/history` | 401 (auth required, boundary closed) |
| `/room` | 401 (auth required, boundary closed) |

The card's verify command passes.

The container smoke job (build, start, probe) is green. The unit test job is
red in CI with 30 failures, all `http.client.RemoteDisconnected` in chat and
fleet tests plus one dashboard assertion; 463 passed, 2 skipped. Those tests
are separate from the served paths and this change does not touch them. The
suite's earlier red was a collection failure caused by the missing
`preflight` module, which this deploy fixes. The 30 connection resets were
reproduced locally as passing (`test_chat_rate_limit`,
`test_chat_csrf_is_required_and_tenant_scoped`,
`test_failed_recompute_stops_that_lane`,
`test_secret_never_returned_in_page_status_or_logs` all pass in about 2 s), so
they look like CI-runner connection resets rather than an app defect. They
need a separate look and are recorded here, not papered over.