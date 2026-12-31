# Qafloor live screens QA, 2026-12-31 (headless browser, browser_exec)

Run by omh-tui from the live session 19:40 +03. Tool: built-in browser (browser_exec, local headless Chromium). Widths: 1280x900 desktop, 390x844 mobile. URL: https://web--qafloor-beta-portal--7kbbg2g652k6.code.run

| page | status | desktop 1280 | mobile 390 | notes |
|---|---:|---|---|---|
| / | 200 | PASS | PASS | title "Qafloor — AI finance control", h1 "Cash moves only when you say so.", no overflow, links to /login, /demo and anchors resolve |
| /login | 200 | PASS | PASS | two forms present (director token, tenant email+password), 5 inputs, no overflow |
| /terms | 200 | PASS | PASS | renders, "DEMO; LAST UPDATED 29 DECEMBER 2026" |
| /privacy | 200 | PASS | PASS | renders, same footer line |
| /demo | 200 | PASS | PASS | read-only demo page, "SAMPLE READ ONLY. No login." |
| /admin/invites | 401 | PASS (gate works) | FAIL layout | 401 unauthorized "Director sign-in required". On mobile the page has no viewport meta, renders at 980px |
| /room | 401 | PASS (gate works) | FAIL layout | 401 "Director session cookie required. POST /login first." same missing viewport |
| /history | 401 | PASS (gate works) | FAIL layout | same as /room |

## Visible defects found

1. The 401 pages (/admin/invites, /room, /history) have no viewport meta tag and their title is two horse emoji, so on a phone the error page renders at 980 px wide and the tab title is meaningless.
2. Empty submit on /login reloads the page and shows no error message in the page text (needs a plain "enter your email and password" line).
3. Small text issue: the 401 page says "POST /login first" in a user-facing message; plain words would do.

## Screenshots

16 files in work/qf-prod/docs/screens/2026-12-31/: landing, login, terms, privacy, demo, admin-invites, room, history at -1280.png and -390.png.

## Unobserved

Signed-in flows: no invite was created and no director token used, so dashboard, /room signed-in, /history signed-in and the approve action are not covered by this pass.

## Fixes applied 2026-12-31 (techie, commit 5124ae1 on qafloor-prod-2026-12-29, not pushed)

| defect | fix | evidence |
|---|---|---|
| 401 pages had no viewport meta and no title | One shared 401 shell in `Handler._send_401` carries `width=device-width, initial-scale=1`, the title `Qafloor — sign in required`, a plain sentence and a sign-in link. /room and /history read "Director session cookie required. Sign in first."; /admin/invites reads "Director sign-in required." The old "POST /login first" wording is gone. Status stays 401. | GET /room, /history, /admin/invites: 401, viewport present, title present, old text absent; /static/room.css returns 200 |
| Empty /login submit reloaded with no message | `handle_login_post` now checks the fields before the credential. Empty, or only one of email/password, re-renders /login with "Enter your email and password." in a `role="alert"` notice and the form intact (HTTP 200). A valid director sign-in still returns 302 to /room. | POST /login with empty fields: 200, message present, form present. Valid director token: 302 /room and /room returns 200 with the room title. Wrong token: 401 with the same shell. |
| New regression tests | `tests/test_qa_screen_shell.py`, five tests: the three gates, empty submit, partial submit, valid director login, wrong token 401 | `pytest tests/test_qa_screen_shell.py -q`: 5 passed |

Verification run 2026-12-31:

- Task command: `pytest tests -q -k "login or unauthorized or viewport or room"` -> 37 passed.
- Full suite: `pytest tests -q` -> 515 passed, 2 skipped.
- The README path checker was red before this card: three paths from earlier commits were missing from the README tree (`docs/DECISION-RIGHTS.md`, `docs/DEPLOY-LOG-2026-12-31.md`, `tests/test_decision_rights.py`) plus the new test file. All four are recorded in the README tree, so the checker is green again.

Live state: the public portal still serves the old page at the time of writing. A read-only GET of https://web--qafloor-beta-portal--7kbbg2g652k6.code.run/room returned 401 with no viewport meta and the text "Director session cookie required. POST /login first." The fix is on the branch only; it reaches the portal after a deploy, which this card did not authorize.
