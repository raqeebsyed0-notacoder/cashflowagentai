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