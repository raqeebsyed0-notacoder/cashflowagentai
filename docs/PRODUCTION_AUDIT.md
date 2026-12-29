# Production audit: Qafloor beta portal dashboard

Date: 2026-12-29. Auditor: omh-tui (chief of staff). Method: omh-production-audit
nine-row matrix. Every line below cites a command run on this date or a file read
in the repo at commit 97c09a9. Anything not observed is marked so.

## What was checked

- Live host: https://web--qafloor-beta-portal--7kbbg2g652k6.code.run
  (Northflank, main branch auto deploy, health probe GET /health port 8123).
- Repo branch main at 97c09a9; suite run locally with PYTHONPATH=src python -m pytest -q.
- CI run 52531844052 on commit 97c09a9: conclusion success
  (https://github.com/raqeebsyed0-notacoder/cashflowagentai/actions/runs/52531844052).

## Readiness matrix

| Row | Status | Evidence |
| --- | --- | --- |
| Build | Yes | Live serves the new build: GET / -> 302 /room, GET /dashboard/ -> 302 /room, GET /room -> 401 without a session (curl, 2026-12-29). Local signed-in render tested in tests/test_tenant_dashboard.py (401 unauth; 200 with tenant cookie; figures equal forecast call). |
| Tests | Yes | Local suite: 453 passed, 2 skipped, 0 failed (`PYTHONPATH=src python -m pytest -q`, 171 s). New tests: tests/test_dashboard_render.py (17), tests/test_tenant_dashboard.py (5), tests/test_dashboard_perf.py (5). |
| CI | Yes | .github/workflows/ci.yml runs on push to main and pull_request: checkout with full history, Python 3.12, pip install -r requirements.txt, pytest tests -q. Observed runs: 52529603869 success (0c3637e), 52530353517 success (6dac969), 52531844052 success (97c09a9). First run failed (shallow clone broke a git show test; fleet tests need a local run folder) and was fixed in ci.yml. |
| Security and privacy | Yes, with notes | Unauthenticated /room, /portal, /chat all 401 live. /dashboard/ and / 302 to /room. CSP on /room 401 response: default-src 'self'; style-src 'self'; frame-ancestors 'none'. Dashboard CSP allows script-src 'self' and connect-src 'self' (no inline script; inline style attributes only). Cookies HttpOnly SameSite=Strict; CASHFLOW_COOKIE_SECURE=1 set on host and the app now also accepts COOKIE_SECURE. Tenant isolation and CSRF (403 without token, 200 with page token) covered by tests. Sample data only, caveat on the page; Qa cannot approve. Notes: CASHFLOW_AGENT_TOKEN absent on host (agent bridge off); the director credential is shared (one token). |
| Performance | Yes for size, browser timing unobserved | First-load assets total 714,988 bytes (index.html 45,248; fonts.css 803; app.js 8,128; 4 Inter TTFs 373,352; video 248,576; poster 38,881), down from about 16.4 MB. Static assets under /static/qafloor-dashboard/ send Cache-Control public, max-age=31536000, immutable and an ETag; If-None-Match returned 304 with 0 bytes (curl). HTML pages stay no-store. Cold-cache browser timing at 1357x871 was not measured in this run (unobserved). |
| Observability | No (gap) | docs/MONITORING.md defines five probes, thresholds and owner. Northflank runs a health probe on GET /health (passing). No uptime monitor or alert channel is configured anywhere; nothing runs the probes on a schedule. |
| Rollback | Yes | docs/ROLLBACK.md with owner (Raqeeb), two paths (Northflank "Deploy earlier build"; git revert and push) and verification curls. Drill on 2026-12-29: revert 16e4f7d live (video 12,430,549 B, no-store) then restore 97c09a9 live (video 248,576 B, immutable), tree equal to the good commit. CI failed on the reverted tree (README listing test) and passed after restore; recorded in ROLLBACK.md. |
| Docs and support | Yes | README.md tree lists every tracked file; docs/ROLLBACK.md, docs/MONITORING.md, docs/CI.md, HOSTING.md, PRODUCTION.md present. Support owner named in the docs. |
| Release communication | No (gap) | No release note or announcement was written or sent. Raqeeb decides what goes to clients. |

## Five modes

- Qafloor invite (tenant sign-in): the mode this release changed. Local end to end
  runs in tests; live host has the tenant store on /data (bogus invite returns 401
  "invite invalid", not 503). A real live invite sign-in was not observed because
  no invite was issued on the host and no invite screen exists yet.
- Free, Nous Portal, BYOK, Local (model brain connect): not exercised in this
  release; no live check recorded here. Unobserved.

## Gaps

P0 (blocks an honest yes):

- No uptime monitor or alert channel. A failure is found only when someone looks.
- Live signed-in flow unobserved: nobody has signed in on the live host with a real
  invite, so the dashboard for a real tenant is proven by tests, not by a live
  session. The product also has no way to issue an invite from the web.

P1:

- TLS renewal cannot be seen from the console (managed by code.run). Observed
  certificate expires 2027-02-11. External expiry check needed.
- Git revert rollback path can turn the README listing test red (seen in the
  drill). Prefer the console "Deploy earlier build" path for incidents.
- CASHFLOW_AGENT_TOKEN absent on the host: agent bridge off live.
- Cold-cache browser timing not measured.

P2:

- Dashboard CSP keeps style-src 'unsafe-inline' for stagger style attributes.
- The 4 MB original fonts and 12.4 MB video remain in git history (before e757246).

## Verdict

PRODUCTION READY: NO

Code, tests, CI, security boundary, performance size, rollback and docs are in
place and observed; the release is held because no uptime monitor exists, no real
live tenant sign-in has been observed, and no release communication was done.
