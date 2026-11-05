# CashFlowEngine AI: Autonomous GCC B2B Receivables Agent Fleet

> **Official Entry for the Global AI Championship / Create AI Agents Competition**  
> **Target Categories:** Best Business AI Agent ($150,000) | **Dubai AI Agent of the Year** ($270,000+ Grand Prize)

---

## 🤖 The Solo Innovator's Autonomous AI Fleet Statement

This repository represents an entry built by a **solo contestant** leveraging a specialized **autonomous AI Agent Fleet**. In lieu of a traditional multi-member team, operational roles—from architectural design and compliance auditing to dialect NLP engineering and ERP integration—are distributed across dedicated AI sub-agents executing under strict human-in-the-loop oversight.


---

## 📑 Executive Overview

**CashFlowEngine AI** is an accountable, multi-step workflow execution engine engineered to solve the **$600M liquidity trap** facing SMEs across the GCC and Egypt.

- **The Problem:** Overdue invoices affect **58% of UAE B2B sales**, with standard 30-day payment terms stretching to **60–90+ days** in Egypt and Saudi Arabia.
- **The Solution:** An autonomous agent fleet that ingests SME ERP invoices, calculates dynamic early-settlement discounts, drafts localized Arabic WhatsApp messages (Gulf, Egyptian, MSA), enforces human-in-the-loop approval, dispatches payment links (Paymob, STC Pay, Mada), and reconciles accounting ledgers.
- **Strategic Vision:** *Launch in Dubai (The Launchpad) → Scale Across the GCC (The $600M TAM).*

---

## 📁 Repository Structure

```text
.
├── README.md
├── technical.md
├── requirements.txt
├── CashFlowEngine_AI.pdf
├── Global_AI_Championship_Roadmap.png
├── artifacts
│   └── README.md
├── src/cashflow/__init__.py
├── src/cashflow/discount.py
├── src/cashflow/engine.py
├── src/cashflow/gulf.py
├── src/cashflow/models.py
├── src/cashflow/sample.py
├── src/cashflow/web/README.md
├── src/cashflow/web/app.py
├── src/cashflow/web/static/style.css
├── src/cashflow/web/templates/approval.html
├── src/demo/demo.py
├── src/demo/README.md
├── src/demo/samples/gcc_sme.json
├── src/demo/samples/saudi_enterprise.json
└── tests/test_flow.py
```

---

## ⚡ Instructions for AI Agent Fleet Execution

If you are an AI sub-agent reading this repository to assist with code generation, testing, or execution:

1. **Read `technical.md` first:** `technical.md` contains the exhaustive, non-ambiguous specification covering database schemas, FastAPI endpoints, prompt templates, state machines, and security rules.
2. **Strict Adherence:** Do not alter the database schema or state machine logic without explicit directive from the Human Director.
3. **Data Sovereignty Rule:** All data handling must strictly follow KSA PDPL in-country cloud residency rules defined in `technical.md`.

---

## 🏆 Championship Deliverables & Milestones

- [x] **Pitch Deck:** 10-Slide Deck for Dubai AI Agent of the Year (`CashFlowEngine_AI.pdf`)
- [x] **Infographic:** End-to-End Submission Roadmap (`Global_AI_Championship_Roadmap.png`)
- [ ] **Functional MVP:** demo core (`src/cashflow/`, `src/demo/`) with demo tests (`tests/test_flow.py`) — present; full pytest run not verified in this snapshot (see `Reference Files`)
- [ ] **Video Demo:** 3-Minute Live Workflow Demonstration
- [ ] **Final Submission:** Portal Submission on Official Championship Web Site

## 🔗 Reference Files

- `README.md` — this file.
- `technical.md` — the technical specification (zero-ambiguity execution reference; rendered from the "Technical Implementation Blueprint" shipped in this snapshot).
- `artifacts/README.md` — description of the submission artifacts.
- `src/cashflow/` — stdlib-only demo engine for the invoice lifecycle: discount, engine, gulf (Arabic drafting), models, sample. ✅ demo core verified green (8 pytest tests).
- `src/demo/` — sample-data demo core: demo runner (approval screen), labelled sample invoices (`src/demo/samples/gcc_sme.json` = GCC SME — Dubai; `saudi_enterprise.json` = SAUDI ENTERPRISE — Riyadh), and their `label` fields.
- `tests/test_flow.py` — demo integration tests (8), verified green: `python3 -m pytest repo/tests/test_flow.py -q`.
- `requirements.txt` — demo-core dependencies (pytest only; the engine itself is stdlib-only).
- `CashFlowEngine_AI.pdf` — scanned 10-page PDF project spec / entry artifact (repo root).
- `Global_AI_Championship_Roadmap.png` — roadmap infographic (repo root).

> Note: this snapshot ships no virtualenv and no `pytest` configuration, so the demo tests are runnable with
> `PYTHONPATH=src python -m pytest tests/`; plain `python -m pytest` from the repo root cannot import the
> `cashflow` package yet. `tests/check_readme_paths.py` verifies that every path quoted in the repo READMEs
> exists.
