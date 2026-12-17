# technical.md

## Appendix: Single-operator Director credential

This prototype uses a single shared Director credential read from the environment
variable `CASHFLOW_DIRECTOR_TOKEN`. This is **not** a multi-user identity system:

- There is one director credential shared across all instances of the application.
- The credential is verified with `hmac.compare_digest` against the session cookie. The
  cookie carries the HMAC digest of the credential, never the credential itself.
- The gate decides who may act; the `by` form field is a display label that names the
  approver in the receipt and audit detail. It is stored percent-decoded (for example
  `Ali%20Khan` becomes `Ali Khan`), it is escaped on every response, and it grants
  nothing: authorisation rests on the session cookie alone.
- A write also requires the per-session CSRF token, so a page that cannot read the
  approval form cannot submit a decision.
- Because there is only one operator, there is no user database, no password store,
  and no per-user authentication flow. The session cookie is the sole authority for
  the duration of the browser session.
- The opt-in flag for binding to non-loopback addresses (`--host 0.0.0.0`) must be
  explicitly provided; the default bind address is `127.0.0.1` (loopback only).

See `requirements-dev.txt` for the `bandit` security linter dependency, and
`README.md` for the C3: append-only tree entry.

## The Director review surface (L18)

`/review/<scenario_id>` renders the expansion decision artefact the scenario run
wrote. It is the same HTTP surface, not a second one: the page is served by
`app.py`, so it passes the same authentication gate, the same per-session CSRF
token check, the same input validation and the same response header set. The
route is read only until the decision is submitted.

- **approve**: the Operations role runs the three workflows the recorded run
  prepared (`wf-01`, `wf-02`, `wf-03`) in their permitted simulated mode. Each
  writes one output record under `fleet/outbox/<scenario_id>/` and appends one
  `workflow_execution` record to the audit trail, carrying the workflow id, the
  recommendation, the approving identity, the timestamp and an inputs digest.
  A workflow that would quote a figure the recomputation did not produce is
  refused before the approval record and before any output record.
- **reject**: one `director_decision` record, and nothing else. No workflow
  runs, no output record is written, and the trail holds no workflow execution
  record for the scenario.

Both decisions are persisted to `data/review-decisions.json` (overridable with
`CASHFLOW_REVIEW_STORE`), so a restart shows the recorded outcome and a second
submission is refused with `409`. The recorded approver is the authenticated
Director session identity, never a client supplied field.