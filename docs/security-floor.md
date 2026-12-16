# Security floor: static and dynamic scans

This note records the security floor for the CashFlowEngine source tree so a
later lane can tell a new finding from a known-clean baseline. It is a record,
not a gate: re-run both checks by hand after changes to `src/`.

Two checks are recorded here.

1. `bandit -r src/ -ll` - static analysis, high and medium severity only.
2. OWASP ZAP baseline scan of the running approval service. ZAP covers the
   runtime surface that bandit cannot judge (headers, cookies, transport,
   information leaks); it does not replace the probe suite in
   `tests/test_web_probe.py`, which attacks the app logic directly.

## Bandit

### Tool and environment

- Tool: bandit 1.9.4 (PyCQA), installed in a throwaway environment at
  `/home/euphoria/euphoria-v2/.hermes/profiles/techie-the-full-stack-developer/cache/scratch/bandit-venv`
  (the command below names that same path).
- That environment lives outside the repository. Bandit is not installed into
  `/usr/bin/python3`, into the repository, or into any live virtualenv.
- Interpreter: Python 3.12.3.

Recreate the throwaway environment anywhere outside the repo:

```bash
python3 -m venv /tmp/bandit-venv
/tmp/bandit-venv/bin/pip install bandit
```

### Command

```bash
/home/euphoria/euphoria-v2/.hermes/profiles/techie-the-full-stack-developer/cache/scratch/bandit-venv/bin/python \
  -m bandit -r /home/euphoria/euphoria-v2/work/cashflowagentai/src/ -ll
```

### Recorded output (2026-12-16)

```text
[main]	INFO	running on Python 3.12.3
Run started:2026-12-16 19:23:44.556381+00:00

Test results:
	No issues identified.

Code scanned:
	Total lines of code: 1313
	Total lines skipped (#nosec): 0
	Total potential issues skipped due to specifically being disabled (e.g., #nosec BXXX): 0

Run metrics:
	Total issues (by severity):
		Undefined: 0
		Low: 0
		Medium: 0
		High: 0
	Total issues (by confidence):
		Undefined: 0
		Low: 0
		Medium: 0
		High: 0
Files skipped (0):
```

Exit status: 0.

## OWASP ZAP baseline scan

### Tool and environment

- Image: `docker.io/zaproxy/zap-stable:latest`, run on the host network so the
  container can reach the loopback-bound service.
- Target: the approval service started locally with
  `CASHFLOW_DIRECTOR_TOKEN=zap-scan-token PYTHONPATH=src /usr/bin/python3 src/cashflow/web/app.py --host 127.0.0.1 --port 8199`,
  scanned at `http://127.0.0.1:8199/login`. The server was stopped after the
  scan and the port verified free.
- The scan is passive: the spider explores, no active attack rules run, so it
  cannot approve or reject an invoice.

### Command

```bash
docker run --rm --network host -v /tmp/lf/zapout2:/zap/wrk:rw \
  docker.io/zaproxy/zap-stable:latest \
  zap-baseline.py -t http://127.0.0.1:8199/login -m 2 -I \
  -r zap-report.html -J zap-report.json
```

### First run, before the header fixes

```text
FAIL-NEW: 0	FAIL-INPROG: 0	WARN-NEW: 6	WARN-INPROG: 0	INFO: 0	IGNORE: 0	PASS: 62
```

Six warnings, all header hygiene: missing anti-clickjacking header, Server
header leaking the interpreter version, no Content-Security-Policy, non-storable
content, no Permissions-Policy, no Cross-Origin-Embedder-Policy.

The app already passed the rule that matters most for this lane:

```text
PASS: Absence of Anti-CSRF Tokens [10202]
```

### Second run, after the header fixes

```text
WARN-NEW: Non-Storable Content [10049] x 3
	http://127.0.0.1:8199/login (200 OK)
	http://127.0.0.1:8199/robots.txt (404 Not Found)
	http://127.0.0.1:8199/sitemap.xml (404 Not Found)
FAIL-NEW: 0	FAIL-INPROG: 0	WARN-NEW: 1	WARN-INPROG: 0	INFO: 0	IGNORE: 0	PASS: 67
```

Exit status: 0.

### Accepted warning

`Non-Storable Content [10049]` is accepted, not silenced. It fires because every
response now carries `Cache-Control: no-store`. Not caching an authenticated
approval screen is the intended behaviour; the rule is about cacheability, not
about a vulnerability. Removing the header to clear the warning would be the
wrong trade.

### Implementation note for the header fixes

The headers live in one constant, `SECURITY_HEADERS` in
`src/cashflow/web/app.py`, and are written by the shared `_send`, `_redirect`
and login paths, so a new route cannot ship without them by accident. The
`Server` response header is set to `CashFlowEngine` so the Python patch level is
no longer advertised.

## Dynamic counterpart: probe suite

`tests/test_web_probe.py` drives a live server over HTTP with no framework
shortcuts and replays the audit payloads: stored `<img src=x onerror=alert(1)>`,
reflected `<script>` on the refused-decision and unknown-invoice pages, a
cross-origin POST without the CSRF token, an unauthenticated POST, and
`by=Ali%20Khan` decoding to `Ali Khan` in the receipt and audit detail. It also
asserts the hardening headers are present.

```bash
PYTHONPATH=src /usr/bin/python3 -m pytest tests/test_web_probe.py -q
```

## Evidence gap

The ZAP scan is passive only. No active attack scan (for example
`zap-full-scan.py`) was run against this surface in this lane, so injection and
authentication-bypass coverage at runtime comes from the probe suite, not from
ZAP.
