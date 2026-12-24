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

```mermaid
flowchart TD
    P["<b>Live 3-Stage Payment Data Platform (Simulated)</b><br/>payment_gateway_api ➔ raw_payments ➔ stg_payments ➔ mart_merchant_summary"]

    subgraph RO[" Strict Read-Only Execution Boundary (0 Writes)"]
        S1["<b>1. Observe & Detect — Polars Observer</b><br/>Rolling baselines • Null / Dupe / Lag SLA ➔ Emits AbnormalSignal"]
        S2["<b>2. Investigate Upstream — CrewAI Investigator</b><br/>get_lineage • query_db_readonly (?mode=ro)<br/>search_logs_readonly • get_recent_deployments"]
        S3["<b>3. Diagnose — CrewAI + Pydantic</b><br/>What / Where / Why • Verbatim Proof • Ruled-Out List • Calibrated %"]

        S1 --> S2 --> S3
    end

    P -- "Metric Drift" --> S1
    P -. "Read-Only Telemetry<br/>(deployments.json, etl_logs.jsonl, pipeline_runs, lineage.json)" .-> S2

    S2 --> AUDIT["<b>Immutable Audit Trail</b><br/>readonly_audit.jsonl"]
    S3 --> UI["<b>Incident Command Center</b><br/>JSON / Markdown Export"]
```

