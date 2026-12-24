# src/cashflow/web

CashFlowEngine **approval screen** (demo core, stdlib-only).

The in-process `cashflow` engine has no web dependency, so this package is a
minimal stdlib HTTP surface over it: one page, one JSON receipt file, nothing
networked.

## Layout

| Path | Purpose |
|---|---|
| `app.py` | `http.server` surface: GET/POST approval routes, JSON receipt persistence, template rendering. |
| `review.py` | The Director review screen: loads the decision artefact and the run cost, runs the prepared simulated workflows on approval, records the decision. |
| `templates/approval.html` | The approval page (tokens `@TOKEN@`, server-side substituted). |
| `templates/review.html` | The Director review page. |
| `static/style.css` | Approval page stylesheet. |
| `static/review.css` | Review page stylesheet (Euphoria brand palette and fonts). |
| `static/euphoria-logo.svg` | The approved Euphoria logo lockup, for the dark hero. |
| `static/fonts/*.ttf` | Questrial and Playfair Display, linked from files rather than a CDN. |
| `data/approvals.json` | Runtime receipt (created on first decision; written to repository root at `data/approvals.json`). |
| `data/review-decisions.json` | Runtime decision record for the review screen (created on first decision). |

## Routes

| Route | Verb | Effect |
|---|---|---|
| `/login` | GET | Director login form, with a link to the public demo. |
| `/demo` | GET | Public sample room, SAMPLE READ ONLY, no login, no forms, no approve/reject/send/reset. Default sample session only, never a tenant session. |
| `/login` | POST | `director_token=...`; on success sets an HttpOnly, SameSite=Strict session cookie and redirects to the approval page. |
| `/approval/<invoice_id>` | GET | Sample draft + dynamic discount + approve/reject form. Requires the Director session cookie. A saved decision is shown back. |
| `/approval/<invoice_id>` | POST | `decision=approve|reject`, `by=...` and `csrf_token=...`. Requires the Director session cookie and this session's CSRF token. Saves the receipt to `data/approvals.json` and re-renders with the state change. |
| `/review/<scenario_id>` | GET | The Director review screen for the expansion decision: the recommendation, the three scenario comparison, the reasons, every figure with its source record, every check that ran and the cost. Requires the Director session cookie. |
| `/review/<scenario_id>` | POST | `decision=approve|reject` and `csrf_token=...`. Requires the Director session cookie and this session's CSRF token. Approval runs the prepared simulated workflows and records each one; rejection records the decision and runs nothing. |
| `/static/<file>` | GET | Stylesheet, brand logo and brand font files (`.css`, `.svg`, `.ttf`, `.woff2`). |

## The expansion review screen (L18)

`review.py` loads the decision artefact written by
`fleet/scenarios/expansion/run.py` (default: newest
`fleet/scenarios/expansion/out/*/artefact.json`, overridable with
`CASHFLOW_REVIEW_ARTEFACT`) and renders `templates/review.html` with
`static/review.css` and the Euphoria brand assets (`static/euphoria-logo.svg`,
`static/fonts/`). On a decision it persists
`data/review-decisions.json` (`CASHFLOW_REVIEW_STORE`) and appends to the L11
audit trail; execution records go to `fleet/outbox/<scenario_id>/`
(`CASHFLOW_REVIEW_OUTBOX`).

## Security gates on the write path

A POST reaches the engine only after three gates pass, in this order:

1. **Authentication**: the `cashflow_director` cookie must hold the HMAC digest of
   `CASHFLOW_DIRECTOR_TOKEN` (constant-time comparison). Missing or forged means
   `401` and no state change.
2. **CSRF**: the submitted `csrf_token` must equal the per-session token rendered
   into the form (constant-time comparison). Missing or wrong means `403` and no
   state change. A cross-origin page cannot read the token, so it cannot submit.
3. **Input validation**: only `approve` and `reject` are accepted.

Only then is the double-submit lock taken. Every echoed value (unknown invoice id,
refused decision, guarded refusal) is HTML-escaped, and the stored approver name is
escaped on every render.

Every response also carries one header set (`SECURITY_HEADERS` in `app.py`):
`X-Frame-Options: DENY`, a `Content-Security-Policy` that forbids framing and
foreign sources, `Referrer-Policy: no-referrer`, a `Permissions-Policy` that
disables camera, microphone and geolocation, cross-origin isolation headers,
`Cache-Control: no-store` (an authenticated approval screen is never cached), and
`X-Content-Type-Options: nosniff`. The `Server` header is `CashFlowEngine`, with no
interpreter version.

## Decision semantics (engine guards preserved)

- Approve from `PENDING_APPROVAL` → `APPROVED` (recorded as `approved_by`).
- Reject from `PENDING_APPROVAL` → `REJECTED` (terminal: never dispatched).
- A non-APPROVED invoice can never be paid/reconciled (engine `PaymentGuardError`).
- Only one sample invoice is served: `CMPD-2026-11-05-0001` (invented sample data,
  no real merchant/gateway references).

## Run

```bash
python3 src/cashflow/web/app.py            # http://127.0.0.1:8123
# then open http://127.0.0.1:8123/approval/CMPD-2026-11-05-0001
```

## Verification

- Demo core checker stays green: `PYTHONPATH=src /usr/bin/python3 -m pytest tests/test_flow.py -q`.
- Wire verification: GET route returns `200` with the draft + discount; approve
  POST records `PENDING_APPROVAL -> APPROVED` in `data/approvals.json` and the
  re-rendered page shows the saved decision and new status; reject follows the
  same path to `REJECTED`.
- Security probes: `PYTHONPATH=src /usr/bin/python3 -m pytest tests/test_web_probe.py -q`
  drives a live server over HTTP and replays the audit payloads (stored
  `<img src=x onerror=alert(1)>`, reflected `<script>`, CSRF-less cross-origin
  POST, unauthenticated POST, `by=Ali%20Khan` decoding). The static floor and its
  recorded bandit output live in `docs/security-floor.md`.
- Lifecycle and durability: `PYTHONPATH=src /usr/bin/python3 -m pytest tests/test_web_server_lifecycle.py -q`
  starts the real server, saves an approval, stops it, starts it again and
  re-reads the saved decision at `200`, checks the second approve is refused
  with `409`, and fires eight concurrent approve/reject requests to prove one
  receipt record and one live invoice status.

C3: This tree follows append-only entries; rebase or overwrite is never performed.