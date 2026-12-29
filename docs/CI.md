# CI

This note says what the CI workflow runs, how to read a red run, and who fixes
it. The workflow is .github/workflows/ci.yml.

## What runs

- Trigger: a push to main, and any pull request.
- Runner: ubuntu-latest.
- Python: 3.12, installed with actions/setup-python.
- Install: `python -m pip install -r requirements.txt`
- Test command: `PYTHONPATH=src python -m pytest -q`

The repository has no pyproject.toml and no setup.py, so the documented install
path is requirements.txt. That file pins mcp==2.4.1 and pytest>=8.0, so the
application dependency and the test dependency arrive in the same step.

## What it does not do

The workflow does not deploy, does not push anywhere, and does not touch the live
host. It runs the test suite on a clean checkout. It does not run bandit or an
OWASP ZAP scan, does not open a browser, and does not measure page weight or load
time. Those checks live elsewhere or are manual.

## Reproduce it locally

With Python 3.12, from the repository root:

```bash
python -m pip install -r requirements.txt
PYTHONPATH=src python -m pytest -q
```

The recorded baseline at commit ba1593f is 448 passed and 2 skipped. Later commits
add tests, so compare against the current main rather than the historical number.
What matters is that no test fails that passed before.

## Reading a red run

1. List recent runs: `gh run list --limit 5`
2. Open the failing run and read only its failed step:
   `gh run view <run-id> --log-failed`
3. Red at the Run the test suite step means the suite failed. Read the first
   failing test name and its traceback. Do not read the whole log.
4. Red or yellow at Install dependencies means the environment failed, not the
   code. Check that requirements.txt still resolves on Python 3.12.
5. Fix the code on a branch, commit, and push. The push starts a new run. A green
   run from an earlier commit is not evidence for the new one.

## Who fixes

Techie, the builder seat, fixes the code. Raqeeb, the founder, approves the merge
and the push to main. No other seat changes a red run without that approval.

## Before a commit is used for a release

A commit is deployable only when a green run exists for that exact commit. The
workflow also runs on push to main, so a red run on main blocks the next deploy
until it is fixed and a new run goes green.

A green pull request run covers the branch. When the pull request merges, the
merge commit is a new commit and gets its own push run on main. Use that run, not
the branch run, as the evidence for the release.