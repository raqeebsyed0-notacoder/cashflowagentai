# Technical Implementation Blueprint: CashFlowEngine AI

> **Target Audience:** Autonomous AI Agent Fleet & Lead System Developers  
> **Purpose:** Zero-ambiguity execution guide for building the functional MVP and production platform of CashFlowEngine AI. All sub-agents (Backend, Database, LLM Prompting, Compliance, Integration) must adhere strictly to these specifications.

---

## 1. System Architecture & AI Agent Fleet Roles

The platform runs as a distributed async microservices system coordinated by Python 3.12, FastAPI, Celery, PostgreSQL (with `pgvector`), and Redis. The workload is partitioned across 6 specialized AI sub-agents:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                                   AI FLEET MATRIX                                      │
├───────────────────┬──────────────────────────────────┬─────────────────────────────────┤
│ Agent Name        │ Primary Responsibility           │ Key Inputs / Outputs            │
├───────────────────┼──────────────────────────────────┼─────────────────────────────────┤
│ IngestionAgent    │ ERP Integration & Normalization  │ Zoho/Xero Webhooks → Unified DB │
│ RiskEngineAgent   │ DSO Calculation & Discounts      │ Invoices → Risk Scores & Offers │
│ DialectLLMAgent   │ Contextual Arabic Generation     │ Invoice Payload → WhatsApp Text │
│ ApprovalGateAgent │ Human Authorization Enforcement  │ Draft Message → Manager Web Queue│
│ DispatcherAgent   │ Payment Rail & WhatsApp Gateway  │ Approved Msg → Paymob/Mada/STC  │
│ PDPLGuardAgent    │ Compliance & Data Sovereignty    │ Payload → AWS KSA Encrypted DB  │
└───────────────────┴──────────────────────────────────┴─────────────────────────────────┘
```

---

## 2. PostgreSQL Relational & Vector Schema

All tables enforce strict constraints, foreign keys, UTF-8 dialect encoding, and zero-trust audit trails.

```sql
-- Enable UUID and Vector Extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "vector";

-- 1. Tenants Table (SME Clients)
CREATE TABLE tenants (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    company_name VARCHAR(255) NOT NULL,
    country_code VARCHAR(3) NOT NULL CHECK (country_code IN ('ARE', 'SAU', 'EGY', 'QAT', 'KWT', 'OMN', 'BHR')),
    currency VARCHAR(3) NOT NULL DEFAULT 'AED',
    erp_type VARCHAR(50) NOT NULL CHECK (erp_type IN ('ZOHO', 'XERO', 'SALLA', 'ZID', 'CUSTOM')),
    erp_auth_credentials JSONB NOT NULL, -- Encrypted AES-256
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 2. Commercial Clients Table (SME's Debtors)
CREATE TABLE commercial_clients (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    client_name VARCHAR(255) NOT NULL,
    primary_phone VARCHAR(50) NOT NULL,
    email VARCHAR(255),
    preferred_language VARCHAR(10) DEFAULT 'ar' CHECK (preferred_language IN ('ar', 'en')),
    preferred_dialect VARCHAR(20) DEFAULT 'gulf' CHECK (preferred_dialect IN ('gulf', 'najdi', 'hijazi', 'egyptian', 'msa')),
    historical_avg_days_late INT DEFAULT 0,
    credit_risk_tier VARCHAR(20) DEFAULT 'MEDIUM' CHECK (credit_risk_tier IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 3. Invoices Table
CREATE TABLE invoices (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    client_id UUID NOT NULL REFERENCES commercial_clients(id) ON DELETE CASCADE,
    erp_invoice_id VARCHAR(100) NOT NULL,
    invoice_number VARCHAR(100) NOT NULL,
    amount NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    currency VARCHAR(3) NOT NULL DEFAULT 'AED',
    issue_date DATE NOT NULL,
    due_date DATE NOT NULL,
    days_overdue INT GENERATED ALWAYS AS (GREATEST(0, CURRENT_DATE - due_date)) STORED,
    status VARCHAR(30) NOT NULL DEFAULT 'INGESTED' 
        CHECK (status IN ('INGESTED', 'RISK_SCORED', 'DRAFTED', 'PENDING_APPROVAL', 'APPROVED', 'DISPATCHED', 'PARTIALLY_PAID', 'RECONCILED', 'CANCELLED')),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT unique_tenant_erp_invoice UNIQUE(tenant_id, erp_invoice_id)
);

-- 4. Dynamic Discount Calculations Table
CREATE TABLE dynamic_discounts (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    invoice_id UUID NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    discount_percentage NUMERIC(5, 2) NOT NULL CHECK (discount_percentage >= 0 AND discount_percentage <= 20),
    discount_amount NUMERIC(12, 2) NOT NULL,
    net_payable_amount NUMERIC(12, 2) NOT NULL,
    expiration_date TIMESTAMP WITH TIME ZONE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 5. Outreach Campaigns & Message Drafts Table
CREATE TABLE outreach_campaigns (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    invoice_id UUID NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    discount_id UUID REFERENCES dynamic_discounts(id) ON DELETE SET NULL,
    generated_text TEXT NOT NULL,
    target_dialect VARCHAR(20) NOT NULL,
    approval_status VARCHAR(20) NOT NULL DEFAULT 'PENDING' CHECK (approval_status IN ('PENDING', 'APPROVED', 'REJECTED', 'MODIFIED')),
    manager_notes TEXT,
    approved_at TIMESTAMP WITH TIME ZONE,
    dispatched_at TIMESTAMP WITH TIME ZONE,
    whatsapp_message_id VARCHAR(100),
    delivery_status VARCHAR(20) DEFAULT 'QUEUED' CHECK (delivery_status IN ('QUEUED', 'SENT', 'DELIVERED', 'READ', 'FAILED')),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 6. Audit Logs Table (KSA PDPL & Compliance Audit)
CREATE TABLE audit_logs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id UUID REFERENCES tenants(id),
    action VARCHAR(100) NOT NULL,
    actor VARCHAR(100) NOT NULL, -- 'SYSTEM_AGENT', 'HUMAN_MANAGER', 'ERP_WEBHOOK'
    payload JSONB,
    ip_address VARCHAR(45),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
```

---

## 3. Core State Machine & Async Workflow Engine

Every invoice moves through a deterministic, irreversible state pipeline:

```
[INGESTED] ──► (RiskEngineAgent) ──► [RISK_SCORED]
                                           │
                                           ▼
                                 (DialectLLMAgent)
                                           │
                                           ▼
                                      [DRAFTED]
                                           │
                                           ▼
                            (ApprovalGateAgent Queue)
                                           │
                                           ▼
                                [PENDING_APPROVAL]
                                     ├──► Rejected ──► [CANCELLED]
                                     └──► Approved
                                           │
                                           ▼
                                       [APPROVED]
                                           │
                                           ▼
                                  (DispatcherAgent)
                                           │
                                           ▼
                                     [DISPATCHED]
                                           │
                             Webhook Payment Settlement
                                           │
                                           ▼
                                     [RECONCILED]
```

---

## 4. FastAPI Endpoint Specifications

### 4.1 Ingestion & Webhook Entry
* **POST `/api/v1/invoices/ingest`**
  * *Header:* `Authorization: Bearer <tenant_jwt>`
  * *Request Body:*
    ```json
    {
      "erp_type": "ZOHO",
      "invoice_id": "INV-2026-9042",
      "client_name": "Al-Amal Logistics LLC",
      "client_phone": "+971501234567",
      "amount": 45000.00,
      "currency": "AED",
      "issue_date": "2026-09-15",
      "due_date": "2026-10-15",
      "dialect": "gulf"
    }
    ```
  * *Response (202 Accepted):* `{"status": "INGESTED", "invoice_uuid": "c3b889e4-..."}`

### 4.2 Human Approval Queue & Release
* **GET `/api/v1/approval/queue`**
  * *Query Params:* `tenant_id=<uuid>&status=PENDING`
  * *Response (200 OK):* List of pending campaigns with invoice details, generated Arabic draft text, dynamic discount breakdown, and risk score.

* **POST `/api/v1/approval/release`**
  * *Request Body:*
    ```json
    {
      "campaign_id": "8f12a4b2-...",
      "decision": "APPROVED", // or "REJECTED", "MODIFIED"
      "modified_text": null,
      "manager_id": "mgr_uae_001"
    }
    ```
  * *Response (200 OK):* `{"status": "DISPATCH_TRIGGERED", "whatsapp_status": "QUEUED"}`

---

## 5. Dialect Prompt Engineering & System Instructions

The `DialectLLMAgent` uses explicit dialect framing rules to maintain high business courtesy while driving urgency.

### System Prompt for `DialectLLMAgent` (Gulf & Saudi Variants)
```text
SYSTEM INSTRUCTION: You are an expert financial communications AI agent for CashFlowEngine AI operating in Dubai and Riyadh. 
Your goal is to draft a polite, highly effective business payment reminder over WhatsApp for an overdue invoice.

RULES:
1. Maintain high commercial respect (تقدير وتوقير تجاري).
2. Never sound aggressive or threat-like. Frame the reminder around mutual business continuity.
3. Incorporate the dynamic early-payment discount if provided.
4. Output in the requested regional dialect (Gulf Arabic for UAE/Qatar/Kuwait, Najdi/Hijazi for Saudi Arabia, Egyptian Arabic for Egypt).
5. Always include placeholder for the secure payment link: {{PAYMENT_LINK}}.

FEW-SHOT EXAMPLAR (Gulf Arabic / UAE):
"السلام عليكم ورحمة الله وبركاته، أستاذ [اسم_العميل]. تحية طيبة وبعد،،
نود تذكيركم بلطف حول الفاتورة رقم [رقم_الفاتورة] بمبلغ [المبلغ] درهم المستحقة في [التاريخ].
حرصاً منا على استمرارية التعاون المثمر، يسعدنا تقديم خصم سداد مبكر بقيمة [مبلغ_الخصم] درهم في حال السداد خلال 5 أيام، ليكون المبلغ النهائي [المبلغ_الصافي] درهم.
يمكنكم السداد الآمن مباشرة عبر الرابط: {{PAYMENT_LINK}}
شاكرين لكم حسن تعاونكم الدائم."
```

---

## 6. Security, Compliance & KSA PDPL In-Country Rules

1. **In-Country Data Sovereignty (Saudi PDPL):**
   - For all tenant accounts registered in Saudi Arabia (`country_code = 'SAU'`), database queries and LLM API calls must be routed strictly through AWS KSA (`me-central-1` Riyadh) infrastructure.
   - Cross-border transmission of unencrypted PII (names, phone numbers, tax IDs) outside KSA is strictly blocked by `PDPLGuardAgent`.
2. **Zero-Retention Inference:**
   - LLM APIs must be invoked with zero-data-retention headers enabled.
3. **AES-256 Encryption:**
   - All ERP OAuth tokens and client phone numbers are stored encrypted at rest using AES-256-GCM.

---

## 7. Step-by-Step Task Assignment for AI Agent Fleet

AI sub-agents executing code development must pick up tasks in the following sequential order:

- **[ ] Task 1 (Database Agent):** Execute PostgreSQL migration script in Section 2 on scratch DB; verify indexes and foreign keys.
- **[ ] Task 2 (Backend Agent):** Initialize FastAPI framework with Pydantic models matching Section 4 endpoints.
- **[ ] Task 3 (Risk Engine Agent):** Implement dynamic discount calculation module (`discount = min(20.0, base_rate + (days_overdue * 0.1))`).
- **[ ] Task 4 (LLM Prompt Agent):** Wire OpenAI/Anthropic/Llama-3 API client with zero-retention headers and dialect prompts from Section 5.
- **[ ] Task 5 (Integration Agent):** Implement Paymob and STC Pay webhook listener functions for payment reconciliation.
- **[ ] Task 6 (QA Agent):** Execute end-to-end integration test (`Ingest -> Risk Score -> Draft -> Approve -> Dispatch -> Reconcile`).

---

*End of Technical Blueprint. Agents may proceed with implementation immediately.*
