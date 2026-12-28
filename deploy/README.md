# Qafloor deploy runbook (trial host)
#
# Host: qafloor.euphoriaexperiences.com
# Target IP: 141.179.116.97 (this server)
# Status at writing: NOT DEPLOYED. No live host service was changed to
# prepare this. The files in this directory are ready; the switch-on waits
# for the Founder's go.
#
# The DNS record belongs to Chris (owner of euphoriaexperiences.com), not to
# this server. He adds the A record; the Founder confirms the host and the
# switch-on.

## 0. Pre-flight (no service changes)
#   docker image inspect qafloor:2026-12-28          # image present and current
#   docker network inspect proxy                     # Traefik is on `proxy`
#   ls -l /path/to/env-file                          # mode 600, outside the repo
#   Confirm DNS: qafloor.euphoriaexperiences.com -> 141.179.116.97
#     (Chris's side; do not add it from this server.)
#   Take a backup snapshot of the current data volume (see backup below).

## 1. Environment
#   cp deploy/env.example /etc/qafloor/env   # outside the repo, chmod 600
#   Fill: HOST=0.0.0.0, PORT=8123, CASHFLOW_ALLOW_NON_LOCAL=1,
#         CASHFLOW_COOKIE_SECURE=1, the two token hashes, CASHFLOW_SESSION_KEY.
#   The portal reads hashes, never raw tokens. Keep raw tokens in the
#   operator's private file.
#   Point QAFLOOR_TENANT_DB / CASHFLOW_AUDIT_FILE inside /app/data if you
#   rename them; the defaults already are.

## 2. Start the portal (no public traffic yet)
#   docker compose -f deploy/compose.yaml up -d
#   docker compose -f deploy/compose.yaml ps      # health: healthy
#   curl -fsS http://127.0.0.1:8123/health        # only if a port is published
#   (The compose unit publishes no port. Check from inside the network:
#    docker run --rm --network proxy curlimages/curl -fsS \
#      http://qafloor:8123/health)

## 3. DNS and certificate
#   After Chris's A record is live and resolving to this host:
#   Add the deploy/traefik/qafloor.yml fragment to the Traefik dynamic config,
#   merge into the existing http: block, then reload Traefik.
#   The file provider has no watch, so a reload/restart is required.
#   Wait for the certificate: Traefik issues via HTTP-01 (letsencrypt-http).
#   If issuance fails, check the record first, then Traefik logs.

## 4. Public checks (after the router is live)
#   curl -sSI https://qafloor.euphoriaexperiences.com/health
#     expect 200, HTTP/2 200, strict-transport-security header
#   curl -sSI https://qafloor.euphoriaexperiences.com/login | grep -i strict-transport
#   curl -sS -o /dev/null -w '%{http_code}\n' \
#     -X POST https://qafloor.euphoriaexperiences.com/invite/accept \
#     -d 'email=x@example.com' -d 'token=too-short'
#     expect 401/400, not 5xx
#   Oversized body check: a POST with a 3 MB body must return 413.
#   Login with a real invited tenant, open /chat, /hire, /settings.
#   Confirm the portal is not reachable on the host's ports directly
#   (no publish in compose).

## 5. Backup before and after
#   python scripts/qafloor_backup_restore.py snapshot <data-dir> <out.tar.gz>
#   python scripts/qafloor_backup_restore.py verify <data-dir>
#   Run the drill (creates two tenants, deletes one, restores, proves login
#   and the audit chain) on a scratch copy before the first real day:
#   python scripts/qafloor_backup_restore.py drill <scratch-data-dir>

## 6. Rollback
#   a) Router off: remove the qafloor fragment from the Traefik config and
#      reload Traefik. DNS can stay; the name will not resolve to the app.
#   b) Portal down: docker compose -f deploy/compose.yaml down
#      (the named volume is kept; nothing is deleted).
#   c) Data problem: stop the unit, restore the snapshot into the volume,
#      start again. The drill proves the restore path.
#   d) Bad certificate: let it expire or issue again after the DNS is correct;
#      do not disable TLS for the trial.
#   e) Full stop: docker compose -f deploy/compose.yaml down (volume kept).

## 7. What the Founder must do
#   - Confirm the trial host: qafloor.euphoriaexperiences.com (not
#     euphoria-vision.com; that name has no record and is not the trial).
#   - Ask Chris to add the A record qafloor -> 141.179.116.97.
#   - Give the explicit go to switch it on (steps 2-4). Until then this
#     card stays prepared and proved locally.