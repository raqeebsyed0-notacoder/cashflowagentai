# CashFlow hosting, Raqeeb server only
Host on Raqeeb server. Do not replace host, no paid hosting, payment last, no secrets in repo. Sample data only, simulated send, no money moves. Access to May 2027, hosted run target 29 Dec 2026, submission 4 Jan 2027 23:59 GST.
Per judge instance: unique CASHFLOW_DIRECTOR_TOKEN, unique CASHFLOW_SESSION_KEY, separate state and audit files on persistent volume, separate container or service unit, resource limits, daily model cost cap in Hermes profile.
Env: HOST=127.0.0.1 behind reverse proxy, PORT per instance, CASHFLOW_COOKIE_SECURE=1, CASHFLOW_ALLOW_NON_LOCAL=1 only behind TLS proxy, CASHFLOW_MCP_STATE_FILE, CASHFLOW_AUDIT_FILE.
Run portal: PYTHONPATH=src python -m cashflow.web.app
Run MCP: PYTHONPATH=src python -m cashflow.mcp_server (stdio, Hermes harness)
Health: GET /health returns ok, no data.
Reverse proxy: TLS, HSTS, request size cap, login rate limit, access logs without tokens or pack contents.
Docker: build from repo, read only filesystem except data volume, non root, restart unless stopped, log rotation.
Backup: daily snapshot data volume and audit JSONL, restore test before 29 Dec, retention to May 2027 then delete judge instances and tokens.
Reset: portal reset per session only. Offboarding revoke token, delete volume.
Monitoring: health, disk, restart count, Hermes cost per day, repeated login fails.
Deployment after server access: pull approved commit, env files outside repo 0600, build, one test instance, health, login, Hermes prepare pack, portal approve, simulate send once, second refused, reset, second judge isolation, backup restore, then judge instances.
Limits: shared token per instance, unsigned state forgeable by write access, approval hash binds content not identity. Real data needs authenticated identity, signed approvals, tenant DB, PDPL review.
Qa model lane: the tenant connects their own Nous Portal key or their own API key at /settings. The key is encrypted at rest per tenant and used only for that tenant's calls; a host key such as NOUS_PORTAL_API_KEY is never read. Without a verified tenant brain Qa is deterministic and the status says not connected. Status shows connected only after a successful validated call. The BYOK base URL is configurable and defaults to the provider's https endpoint; plain http is allowed only on loopback. Qa has no approve route and simulate refuses before director approval.
Muse test credentials: host env carries only `CASHFLOW_DIRECTOR_TOKEN_HASH` and `CASHFLOW_AGENT_TOKEN_HASH` SHA-256 hex. Raw test credentials stay in Muse private files, never repo or chat. No Raqeeb credential is needed for E2E verification.
E2E: `scripts/qafloor_e2e.py` local mock Solar full loop, or `--base-url` with private director/agent credential files for deployed verification.
