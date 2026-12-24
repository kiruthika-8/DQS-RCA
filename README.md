# DQS-RCA — Autonomous Read-Only Data Platform RCA Agent

**DQS-RCA** is an autonomous **Observe → Investigate → Diagnose** agentic workflow that detects abnormal signals on a live data platform, traces failures upstream across lineage, SQL tables, structured ETL logs, and recent deployments, and produces a **calibrated, evidence-backed Root Cause Diagnosis** — while enforcing **strict read-only access** against every system it investigates.

---

## Problem Statement & Purpose

When a live data pipeline breaks, monitoring tools only alert on downstream symptoms (for example, *"Null amount rate in `mart_merchant_summary` spiked to 90%"*). Engineers lose hours jumping across SQL warehouses, lineage DAGs, ETL service logs, and deployment history to locate the true origin. At the same time, giving an AI agent write access to production databases creates unacceptable data-corruption risk.

**DQS-RCA** automates cross-system incident triage in ~25 seconds with:
- **Zero mutation risk** enforced at both the application and database-engine layers.
- **Verbatim forensic evidence** attached to every claim (exact SQL queries, log excerpts, deployment diffs).
- **Deterministic confidence calibration** grounded in the number of independent corroborating sources.

---
## Demo
https://drive.google.com/file/d/1u7nbJ9GvDBjn0Wacl6zUmloCfh2UtxTQ/view?usp=sharing

## End-to-End Agentic Workflow

```text
┌────────────────────────────────────────────────────────────────────────────┐
│               LIVE 3-STAGE PAYMENT DATA PLATFORM (SIMULATED)               │
│  payment_gateway_api ──► raw_payments ──► stg_payments ──► mart_merchant   │
│     (deployments.json)    (etl_logs.jsonl)  (pipeline_runs)  (lineage.json)│
└───────────────────────────────┬──────────────────────────────┬─────────────┘
                                │ Read-Only Telemetry          │ Metric Drift
┌───────────────────────────────▼──────────────────────────────▼─────────────┐
│                STRICT READ-ONLY EXECUTION BOUNDARY (0 WRITES)              │
│                                                                            │
│  [1. OBSERVE & DETECT]      [2. INVESTIGATE UPSTREAM]     [3. DIAGNOSE]    │
│   Polars Observer            CrewAI Investigator          CrewAI + Pydantic│
│   • Rolling baselines   ──►  • get_lineage            ──►  • What/Where/Why│
│   • Null/Dupe/Lag SLA        • query_db_readonly (?mode=ro)• Verbatim Proof│
│   • Emits AbnormalSignal     • search_logs_readonly        • Ruled-Out List│
│                              • get_recent_deployments      • Calibrated %  │
└───────────────────────────────┬──────────────────────────────┬─────────────┘
                                ▼                              ▼
                  Immutable Audit Trail              Incident Command Center
                  (readonly_audit.jsonl)             (JSON / Markdown Export)
