# Technical Summary: CashFlowEngine AI

> **This document describes the system that exists plus the Hermes fleet this plan builds.**
> **Every forward-looking statement sits under a heading containing `PLANNED` or `NOT IMPLEMENTED`.**
> **README rule 6:** no agent should claim unimplemented work as present.

---

## 1. System Architecture

The CashFlowEngine AI prototype is a Python-based in-memory invoice workflow engine. It uses the Python standard library only — no external frameworks, databases, or message queues are required to run the core prototype.

```text
CashFlowEngine — in-memory invoice state machine
├── Invoice models (src/cashflow/models.py)
├── Discount calculator (src/cashflow/discount.py)
├── Gulf Arabic drafting (src/cashflow/gulf.py)
├── Approval & rejection (src/cashflow/web/app.py)
├── Dispatch & reconciliation demo
└── Sample datasets (src/demo/samples/)
```

The engine enforces a deterministic state pipeline:

```
[INGESTED] → [RISK_SCORED] → [DRAFTED] → [PENDING_APPROVAL]
     │                │              ├── Rejected → [CANCELLED]
     │                └─────────────── Approved → [APPROVED]
                                                       │
                                                   ▼
                                              [DISPATCHED]
                                                   │
                                                   ▼
                                              [RECONCILED]
```

Key constraints preserved from the existing codebase:
- Discount caps at 20% and never exceeds it (discount.py:49-51)
- Gulf Arabic draft keeps `{{PAYMENT_LINK}}` and never fabricates a URL (gulf.py:36)
- Invoice status values are strictly enumerated (INGESTED, RISK_SCORED, DRAFTED, PENDING_APPROVAL, APPROVED, DISPATCHED, PARTIALLY_PAID, RECONCILED, CANCELLED)

---

## 2. Data Model (In-Memory)

The repository contains in-memory data models defined in `src/cashflow/models.py`. These represent invoice data and lifecycle state without a backend database.

- **No SQL schema is tracked** — `find . -name '*.sql'` is empty

The model layer validates invoice fields, computes dynamic discounts, and supports the state transition logic. Sample data files (`src/demo/samples/*.json`) are explicitly labelled as sample/simulated (README line 114) and used for repeatable demonstration without real company accounts.

---

## 3. Security & Compliance (What Actually Exists)

- **No cross-border data sovereignty enforcement** beyond what the code explicitly provides
- **No PDPL compliance code** exists beyond documented intent

The repository is PDPL-aware in intent only: sample data is labelled, and the codebase acknowledges the need for in-country data handling without implementing it.

---

## 4. Hermes Fleet Coordination (PLANNED)

This CashFlowEngine AI prototype WILL BE built **on the Hermes agent framework**. The Hermes framework WILL PROVIDE:

- Agent profiles with instructions, skills, and tool permissions
- DAG-based delegation via `omh_dag` nodes
- Model-agnostic routing (Nous Portal, OpenRouter, OpenAI, custom endpoints)
- `.omh/runtime/runs/<run-id>/` evidence trail for delegation, tool use, verification, and execution results

**The ten specialist roles** (CFO Lead/Orchestrator, Financial Analyst, Cash Flow Analyst, Receivables, Payables, Risk Analyst, Forecasting, Financial Strategy, Verification, Operations) WILL BE defined as `SKILL.md` files installed via Hermes skills infrastructure. They do **not** imply separate model instances — roles are responsibility labels coordinated through Hermes (README line 36, rule 70).

**The project WILL USE actual Hermes capabilities and interfaces** (README line 70). No separate orchestration framework is invented.

---

## 5. Future platform — NOT IMPLEMENTED

> **Appendix: The following describes capabilities that are not yet built.** These exist as design intent preserved from the original Technical Implementation Blueprint. No code, database, or infrastructure implements what is described below. Forward-looking statements are clearly marked so agents do not mistake them for shipped functionality.

### FastAPI & API Endpoints (NOT IMPLEMENTED)

The following endpoints are **not implemented** and exist only as design intent:

- **POST `/api/v1/invoices/ingest`** — receives ERP webhook payloads and ingresses invoices
- **GET `/api/v1/approval/queue`** — returns pending approval campaigns with invoice details
- **POST `/api/v1/approval/release`** — releases an approved campaign to the dispatch queue

These would be implemented with FastAPI, but no FastAPI framework or API routes exist in the repository today.

### Celery & Async Workflow (NOT IMPLEMENTED)

- Celery task queue for background invoice processing
- Async workflow pipeline orchestrating the state machine across worker processes
- Scheduled discount expiration and outreach campaign timing

No Celery configuration, workers, or task queues exist in the repository.

### PostgreSQL with pgvector (NOT IMPLEMENTED)

- Relational database with 6 tables (tenants, commercial_clients, invoices, dynamic_discounts, outreach_campaigns, audit_logs)
- Vector extension for similarity search on invoice data
- Foreign key constraints, UUID generation, and stored procedures

No PostgreSQL database, no `vector` extension, and no SQL migration scripts exist. `find . -name '*.sql'` is empty.

### Redis (NOT IMPLEMENTED)

- Cache layer for rate limiting, session storage, or workflow state

No Redis server or integration exists.

### AES-256-GCM Encryption (NOT IMPLEMENTED)

- All ERP OAuth tokens and client phone numbers encrypted at rest using AES-256-GCM
- Key management and rotation infrastructure

No AES-256-GCM encryption code exists in the repository.

### Paymob/STC Pay Payment Rails (NOT IMPLEMENTED)

- Payment gateway webhook listeners for payment reconciliation
- Integration with Paymob and STC Pay payment providers
- WhatsApp message ID tracking and delivery status

No Paymob or STC Pay integration exists.

### AWS me-central-1 Routing (NOT IMPLEMENTED)

- Database queries and LLM API calls routed through AWS KSA (`me-central-1` Riyadh) infrastructure for Saudi tenants
- Cross-border transmission blocking for unencrypted PII

No AWS infrastructure or routing logic exists.

### Six-Agent Microservice Matrix (NOT IMPLEMENTED)

The following agents are **not built** and exist only as design intent:

| Agent Name | Primary Responsibility | Status |
|---|---|---|
| IngestionAgent | ERP Integration & Normalization (Zoho/Xero Webhooks → Unified DB) | NOT IMPLEMENTED |
| RiskEngineAgent | DSO Calculation & Discounts (Invoices → Risk Scores & Offers) | NOT IMPLEMENTED |
| DialectLLMAgent | Contextual Arabic Generation (Invoice Payload → WhatsApp Text) | NOT IMPLEMENTED |
| ApprovalGateAgent | Human Authorization Enforcement (Draft Message → Manager Web Queue) | NOT IMPLEMENTED |
| DispatcherAgent | Payment Rail & WhatsApp Gateway (Approved Msg → Paymob/Mada/STC) | NOT IMPLEMENTED |
| PDPLGuardAgent | Compliance & Data Sovereignty (Payload → AWS KSA Encrypted DB) | NOT IMPLEMENTED |

These agents would be implemented as Hermes skills, but no skill definitions or agent code exist beyond the in-memory prototype foundation.

---



---

### 7. Security Design (PRESERVED)

- **Single-operator credential**: This prototype uses a single shared `CASHFLOW_DIRECTOR_TOKEN` environment variable for director authentication. This is a championship prototype with one human director, so a single-operator credential is the right size; it is NOT a multi-user identity system. Authorisation rests on the session cookie (which holds the HMAC digest of the credential, never the credential). The client-supplied `by` field is a display label naming the approver in the receipt and audit detail; it grants nothing, it is percent-decoded on input, and it is escaped on every render. Enforced by `tests/test_web_probe.py`.
- **CSRF protection**: Per-session tokens are minted on GET and required on POST to prevent cross-site request forgery.
- **XSS prevention**: All values reaching HTML are escaped via `html_escape()` to prevent stored and reflected XSS attacks.
- **Origin binding**: The server refuses to bind to non-loopback addresses without an explicit `CASHFLOW_ALLOW_NON_LOCAL=1` opt-in flag.## 6. Existing Prototype Foundation (Preserved)

The repository already contains a working financial workflow prototype that forms the foundation for the broader CFO experience:

| Existing component | Current purpose |
|---|---|
| `CashFlowEngine` | Runs the in-memory invoice workflow and its state transitions |
| Invoice models | Represent invoice data and lifecycle state |
| Discount calculator | Calculates early-settlement discounts |
| Gulf Arabic drafting | Produces localized collection-message text |
| Approval and rejection | Demonstrates a human decision gate |
| Dispatch and reconciliation demo | Demonstrates the later stages of the invoice workflow |
| Sample datasets | Provide repeatable GCC SME and Saudi enterprise demo scenarios |
| Tests | Check the existing workflow and its key rules |

The receivables workflow is an initial financial operations capability within the CFO concept. It is not the entire product vision. All sample records and simulated integrations are clearly labelled as sample or simulated wherever they appear (README line 114-116).

---

**End of technical summary.**
