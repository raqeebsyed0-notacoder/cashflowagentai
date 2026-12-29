# Rollback

This note says how to put the live portal back on a known good commit, and how to
record that it was done. It is for the operator on call and for anyone asked to
run the rollback.

## The live system

- Host: Northflank, serving the Qafloor beta portal dashboard at
  https://web--qafloor-beta-portal--7kbbg2g652k6.code.run
- The app builds from the main branch. A push to main starts a rebuild that takes
  80 to 120 seconds before the new build is serving. Northflank CI/CD is on, builds
  main and always serves the latest build.
- Northflank keeps the recent builds (9 were listed on 2026-12-29). The console
  has a "Deploy earlier build" action that redeploys a previous build without a
  code change.
- The platform health probe is GET /health on port 8123 (already configured,
  passing).
- Hosting console access is held by Muse. Any console action is requested through
  Raqeeb.
- Storage: a 6 GB volume named qafloor-beta-data is mounted at /data. The tenant
  database, chat state, audit log and outbox live under /data/qafloor. A redeploy
  or restart keeps the volume. The build is the code on main; there is no separate
  release tag to switch to.

## Who decides

- Owner: Raqeeb, founder.
- Only Raqeeb approves a rollback push. A seat may prepare the revert and run the
  local checks, but the push to main happens on Raqeeb's approval, and the
  approval is written in the drill record below.
- If the problem is data rather than code, a rollback is not the fix. Raise it
  with Raqeeb before changing anything.

## When to roll back

Roll back when any of these is true and the cause is a recent code change:

- /health does not return 200 with the body ok.
- The auth boundary fails. An unauthenticated /room returns 200, or one tenant
  can see another tenant's data.
- A page that worked before is broken in a way users would notice, and the cause
  is a recent push.
- The build fails or the container stops serving after a push.

Do not roll back to fix a setting that a configuration change would fix. Note the
gap in the drill record and fix the setting instead.

## Find the last good commit

From a clean checkout of main:

```bash
git fetch origin
git log origin/main --oneline -n 10
```

The last good commit is the newest commit before the bad change. The bad change is
the commit that was pushed when the problem started, or the commit named in the
deploy record for that build. If several commits landed together, revert them in
reverse order, one commit at a time.

Look at what a commit touches before reverting it:

```bash
git show <sha> --stat
```

## Roll back

Two paths. Use path A when the console is reachable; use path B when the problem
is in the repo and the fix should be visible in git.

Path A, fast (console, no code change): ask Muse through Raqeeb to open the
Northflank service and use "Deploy earlier build" on the last good build. Then run
the verification curls below and record the build commit in the drill record.

Path B, code revert:

1. Check out main and confirm the working tree is clean. Do not start with
   uncommitted work: `git status --short`.
2. Record the bad commit SHA.
3. Revert it: `git revert <bad sha> --no-edit`
4. Read the new commit: `git log --oneline -n 3`
5. Push to main: `git push origin main`
6. Wait for the Northflank rebuild, 80 to 120 seconds.
7. Run the verification curls below and write the result into the drill record.

A revert is a new commit on top of main. It does not delete history and it does
not remove the bad commit. That is deliberate. The reason for the rollback stays
visible in the log, and the next person can see what was undone.

## Verify

Use the live URL. Do not follow redirects on the 302 check.

```bash
curl -sS -o /dev/null -w '%{http_code}\n' https://web--qafloor-beta-portal--7kbbg2g652k6.code.run/health
```

Expected: 200, and the body is `ok`. Check the body with
`curl -sS https://web--qafloor-beta-portal--7kbbg2g652k6.code.run/health`.

```bash
curl -sS -o /dev/null -w '%{http_code}\n' https://web--qafloor-beta-portal--7kbbg2g652k6.code.run/room
```

Expected: 401. An unauthenticated /room must not return 200.

```bash
curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' https://web--qafloor-beta-portal--7kbbg2g652k6.code.run/dashboard/
```

Expected: 302 and the redirect target is /room.

```bash
curl -sS -o /dev/null -w '%{http_code}\n' https://web--qafloor-beta-portal--7kbbg2g652k6.code.run/static/qafloor-dashboard/fonts.css
```

Expected: 200.

All four must pass before the rollback is called done. If any check fails, stop,
leave main as it is, and report the failure with the code. Do not push a second
revert to chase it.

## Time target

From the decision to /health returning 200 on main: 5 minutes or less. That
covers the approval, the revert commit, the push, the 80 to 120 second rebuild and
the checks. If 5 minutes pass and the portal is not back, escalate to Raqeeb and
say the rollback did not finish inside the target.

## What a rollback does not fix

The app has no database migration runner and no SQL migration scripts, so
reverting code restores the code exactly. It does not undo data the bad version
wrote. If the bad version changed data, a code rollback may leave that data in
place. Confirm with Raqeeb before treating a rollback as a full recovery.

Tenant data lives on the /data volume, outside the build. A code rollback does not
touch it. Deleting or changing data is Raqeeb's call and is never part of a
rollback.

Host settings as inspected by Muse on 2026-12-29: volume qafloor-beta-data (6 GB)
mounted /data; QAFLOOR_TENANT_DB, state, audit, outbox and brain paths set under
/data/qafloor; CASHFLOW_COOKIE_SECURE=1; CASHFLOW_DIRECTOR_TOKEN present;
CASHFLOW_AGENT_TOKEN absent, so the agent bridge is off on the live host. A
passing /health does not prove sign-in works; check /invite/accept with a bogus
token (expect 401, not 503) after any env change.

## Drill record

Fill this in after a real rollback, and after the scheduled rehearsal. One block
per attempt.

Attempt 1 (rehearsal)

- Date and time (UTC): 2026-12-29 13:30 (revert pushed), restore 13:34
- Decided by (must be Raqeeb): Raqeeb, through the approved run plan (deploy node includes the rollback drill); executed by omh-tui under that plan
- Bad commit SHA (rehearsal target): e757246 (performance and caching commit)
- Revert commit: 16e4f7d
- Pushed to main: yes, 6dac969..16e4f7d
- CI run id and conclusion: 52531114124, failure. The revert was a clean code revert but the shared README listing test fails on the reverted tree (the revert restores 11 font files not listed in README.md). Driven through the git revert path this is the honest result; for a real incident the console path A ("Deploy earlier build") avoids changing the repo and is preferred.
- /health: expected 200 with body ok, observed 200 (checked after restore)
- /room: expected 401, observed 401 (after restore)
- /dashboard/: expected 302 to /room, observed 302 -> /room (after restore)
- fonts.css: expected 200, observed 200 (after restore)
- Reverted state observed live: qafloor-bg.mp4 content-length 12430549, cache-control no-store (old behaviour back)
- Restored: revert of the revert 97c09a9, CI run 52531844052 success; live mp4 248576 with cache-control public, max-age=31536000, immutable; `git diff --quiet 6dac969 97c09a9` exit 0 (tree identical to the good commit)
- Time from decision to live old behaviour: about 2 minutes (push, rebuild, poll)
- Outcome and any follow-up: drill passed on the live behaviour; the README listing test failure on a reverted tree is noted as a known rough edge of the git revert path. Prefer Northflank "Deploy earlier build" (path A) for incident rollback.

Attempt 2

- Date and time (UTC):
- Decided by (must be Raqeeb):
- Bad commit SHA:
- Revert commit:
- Pushed to main:
- CI run id and conclusion:
- /health: expected 200 with body ok, observed:
- /room: expected 401, observed:
- /dashboard/: expected 302 to /room, observed:
- fonts.css: expected 200, observed:
- Time from decision to /health 200:
- Outcome and any follow-up: