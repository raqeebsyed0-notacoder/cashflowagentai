# Monitoring

This note says what to check on the live Qafloor beta portal, how often, what
counts as a failure, who is alerted, and what to do next. It is the monitoring
plan for the host at
https://web--qafloor-beta-portal--7kbbg2g652k6.code.run.

## Cadence and alert rule

- Check every 5 minutes.
- A single failed probe is a warning. Recheck once after 5 minutes.
- Two consecutive failures of the same probe is an alert.
- Exception: /room returning 200 to an unauthenticated request is a security
  failure, not a blip. Raise the alert immediately, even on the first failure.
- An alert goes to Raqeeb, the owner. Techie, the builder seat, does the fix work
  and prepares any change. Only Raqeeb approves a push to main or a rollback.

## Probes and thresholds

| # | Probe | Pass | Failure means |
|---|-------|------|---------------|
| 1 | GET /health | 200, body ok or degraded: <component> <reason> | The process is not serving |
| 2 | GET /room with no cookies | Must not be 200. Expected 401 | The auth boundary is open. Treat as urgent |
| 3 | GET /dashboard/ | 302 with Location /room | Routing broke, or the dashboard is served without the redirect |
| 4 | GET /static/qafloor-dashboard/fonts.css | 200 with content-type text/css | The asset path is broken or the server errors |
| 5 | TLS certificate on the live host | Valid, notAfter 2027-02-11 | Expired, or fewer than 30 days left, or the wrong certificate |
| 6 | GET /ready | 200 and body exactly ok while the tenant DB and audit are usable; 503 naming the failed serving component otherwise | The tenant DB or audit file is unavailable, so the portal cannot serve its tenant data. The expiry sweep is not part of this probe: a stopped, stale or erroring sweep shows as degraded on /health and never restarts the platform |

Probe 6 is checked the same way: no cookie, no redirect. The sweep state is read from /health, which answers 200 with "degraded: sweep <reason>" when the sweep is stopped, stale or erroring, and "ok" when it is running and current. A missing Northflank token stops the sweep on purpose and shows the same degraded line with the reason, while /ready stays 200.

## Checks by hand

Run these when a probe fails, or when you want a reading without a monitor.

```bash
BASE=https://web--qafloor-beta-portal--7kbbg2g652k6.code.run

curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"
curl -sS "$BASE/health"
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/room"
curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' "$BASE/dashboard/"
curl -sS -o /dev/null -w '%{http_code} %{content_type}\n' "$BASE/static/qafloor-dashboard/fonts.css"

echo | openssl s_client -connect web--qafloor-beta-portal--7kbbg2g652k6.code.run:443 \
  -servername web--qafloor-beta-portal--7kbbg2g652k6.code.run 2>/dev/null \
  | openssl x509 -noout -dates
```

The TLS line should show notAfter=Feb 11 2027. Read it in UTC.

## Recovery path

If a probe fails twice and the cause is code, follow docs/ROLLBACK.md. The owner
approves the rollback push. If the cause is a setting or a missing environment
value, fix that instead and record why a rollback was not needed. If the portal
does not recover within 15 minutes of the first failure, Raqeeb decides whether
to roll back.

## Known gaps

- No HTTP uptime monitor or alert channel is configured yet (Northflank has none
  built in; its platform health probe only checks GET /health on port 8123 and
  does not alert a person). The probes above are a manual checklist. Nothing in
  the repository runs them on a schedule, and a checklist nobody runs is not
  evidence that the site is healthy. An external checker is needed; a scheduled
  GitHub check on the same probes is the free option.
- Host settings changed on 2026-12-29 (Muse): volume qafloor-beta-data (6 GB)
  mounted /data, tenant, state, audit, outbox and brain env vars set under
  /data/qafloor, CASHFLOW_COOKIE_SECURE=1. Live check same day: a bogus invite
  returns 401 (invite invalid), no longer 503, so the tenant store is live.
  CASHFLOW_AGENT_TOKEN is still absent, so the agent bridge is off live.
- TLS is managed by code.run; the Northflank console shows no expiry date and no
  auto-renew switch, so renewal cannot be verified from our side. The observed
  certificate expires 2027-02-11; probe 5 watches it from outside.
- Monitoring uses anonymous requests only. There is no synthetic signed-in probe,
  so the dashboard as a signed-in user sees it is not checked here.
- Not monitored by this document: agent run history, audit log writes, outbound
  mail, and the background job state. Those have no live check recorded here.
- The dashboard performance budget is measured separately and is not a probe in
  this list.