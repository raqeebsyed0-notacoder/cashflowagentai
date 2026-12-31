# Qafloor decision rights (founder-approved policy, 2026-12-31)

Status: approved by Raqeeb on 2026-12-31. This page records the policy and where the product enforces it.

## The rule, as approved

- The approver of a Qafloor decision is the client's owner or director role, acting from the dashboard. Nothing else approves.
- Qafloor staff never approve a decision on a client's behalf.
- Qa (the AI) cannot approve. A viewer sees "Director decision required" and no approve or reject form.
- The role is set when the client invite is created (owner, director or viewer), so the client controls who may approve.
- Every approval records the named approver and appears on the /history page.
- Finance co-approval (two keys) is not part of this decision; it is a per-client setting to consider later.
- Scale note: Qafloor never moves money; the approval authorises Qafloor's recommendation only.

## What that means in the product

- Only a client user with the owner or director role can approve or reject a decision from the dashboard.
- A viewer cannot approve. The room hides the approve and reject controls, and the dashboard shows "Director decision required" instead of an action. A viewer who posts an approval anyway is refused before anything is written.
- Qafloor staff cannot approve on a client's behalf. A staff login is not a client session, so it cannot act on a client's pack.
- Qa cannot approve. The AI can prepare a pack and run the forecasts, but there is no approval route for it.
- The role comes from the invite, not from the browser. A viewer posting a director role or a borrowed name is still refused.
- An approval records the signed-in client user as the approver: email, user id and role. A name typed into the form is ignored.
- The approval appears on the /history page, newest first, with the subject, the decision and the approver.
- A refusal writes no approval row and leaves the state unchanged.

## What approval authorises

The approval authorises Qafloor's recommendation. It does not move money. Qafloor never moves money, and simulated sending is not a payment. The client's finance team decides any actual payment.

## Not in this decision

Finance co-approval with two keys is deliberately out of scope here. It is a per-client setting to consider later, after this policy is working.

## Where the product enforces it

- The tenancy store holds each client user's role and ranks viewer, director and owner. An approval requires director or above.
- The approval room checks the signed-in session on every approval request, not only the page. The page hides the controls for a viewer, but the server still refuses a viewer's request with no write.
- The agent bridge exposes forecast, actions, prepare and simulate only. An agent approval attempt returns "No approval route exists for agents" and writes nothing.
- A shared staff login is not a tenant session. It cannot reach a client's pack, so a staff attempt on a client decision is refused with nothing written.

The named approver is the signed-in user's email, because the tenancy store holds one identity per email and no separate display name.

## Proof

`tests/test_decision_rights.py` drives the real web handler over HTTP with real tenant sessions from the tenancy store. It covers:

- a viewer is refused, no approval row is written and the state is unchanged
- a viewer cannot escalate the role from the browser
- a director approves, the row carries the signed-in approver, and /history shows the approver
- an owner approves on the same terms and is named
- Qa cannot approve through the agent bridge and cannot approve the portal with a bearer token
- the shared staff login cannot approve a client's pack

## Source

- Founder policy message, 2026-12-31.
- Enforcement: `src/cashflow/tenancy.py` (roles and approval check), `src/cashflow/web/app.py` (session gate on the approval route), `src/cashflow/web/room.py` (approval write and audit row).
- Proof: `tests/test_decision_rights.py`.