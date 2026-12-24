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

<img width="600" height="480" alt="image" src="https://github.com/user-attachments/assets/96ba45ea-e114-4c01-854e-eecb7cb34786" />

## Authors

Kiruthika C G ,Visagan G


