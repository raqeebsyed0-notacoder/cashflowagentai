# Security floor: bandit over src/

This note records the static-analysis floor for the CashFlowEngine source tree
so a later lane can tell a new finding from a known-clean baseline. It is a
record, not a gate: the check must be re-run by hand after changes to
`src/`.

## Tool and environment

- Tool: bandit 1.9.4 (PyCQA), installed in a throwaway virtualenv at
  `/home/euphoria/euphoria-v2/.hermes/profiles/techie-the-full-stack-developer/cache/scratch/bandit-venv`.
- That virtualenv lives outside the repository and is not a project
  dependency. Nothing was installed into `/usr/bin/python3`, into the
  repository, or into any live virtualenv.
- Interpreter: Python 3.12.3.

Recreate the throwaway environment anywhere outside the repo:

```bash
python3 -m venv /tmp/bandit-venv
/tmp/bandit-venv/bin/pip install bandit
```

## Command

```bash
/home/euphoria/euphoria-v2/.hermes/profiles/techie-the-full-stack-developer/cache/scratch/bandit-venv/bin/python \
  -m bandit -r /home/euphoria/euphoria-v2/work/cashflowagentai/src/ -ll
```

`-ll` reports only MEDIUM and HIGH severity findings, so an empty result here
means the floor is clear at those levels.

## Recorded output (2026-12-16)

```text
[main]	INFO	profile include tests: None
[main]	INFO	profile exclude tests: None
[main]	INFO	cli include tests: None
[main]	INFO	cli exclude tests: None
[main]	INFO	running on Python 3.12.3
Run started:2026-12-16 19:18:06.865424+00:00

Test results:
	No issues identified.

Code scanned:
	Total lines of code: 1298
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

## Dynamic counterpart

The black-box probes in `tests/test_web_probe.py` cover what a static scanner
cannot see: stored and reflected XSS through the live approval endpoint, CSRF,
unauthenticated writes, and percent-decoding of the approver name. Run them
with:

```bash
PYTHONPATH=src /usr/bin/python3 -m pytest tests/test_web_probe.py -q
```
