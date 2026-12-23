# CashFlow

Cash decision support for one director of a trading company. Figures come from code, the agent prepares, the **Director** decides.

## Language

**Director**:
The human who approves or rejects a **Pack**. Never the agent.
_Avoid_: User, admin, approver bot

**Pack**:
Figures, draft, assumptions and content hash as one unit prepared for a **Director** decision.
_Avoid_: Proposal, document, message

**Approval**:
A **Director** decision bound to one **Pack** hash. Any change to the **Pack** voids it.
_Avoid_: Confirmation, sign-off, OK

**Simulated send**:
A recorded rehearsal of sending an approved **Pack**. Nothing reaches a customer.
_Avoid_: Sent, dispatched, delivered

**Action**:
An allowed step within the **Director** discount cap, such as confirming a payment date or offering early payment.
_Avoid_: Recommendation, task, option

**Scenario**:
One named cash future: base, late_30 or early_2pct. No other names.
_Avoid_: Forecast variant, simulation, case
