# DQS-RCA — Autonomous Read-Only Data Platform RCA Agent

**DQS-RCA** is an autonomous **Observe → Investigate → Diagnose** agentic workflow that detects abnormal signals on a live data platform, traces failures upstream across lineage, SQL tables, structured ETL logs, and recent deployments, and produces a **calibrated, evidence-backed Root Cause Diagnosis** — while enforcing **strict read-only access** against every system it investigates.

---

## Core Idea

* **Symptoms ≠ Root Cause:** Downstream dashboard anomalies usually start upstream (API schema changes, Kafka retry storms, or ETL config bugs).
* **Safe by Architecture, Not Prompting:** Giving an AI agent write access to production is unsafe. Every agent in DQS-RCA is strictly read-only, and no write tools exist anywhere in the agent toolset.
* **Verify Before Asking a Human to Approve:** Instead of handing engineers an untested text suggestion, DQS-RCA clones the database via a read-only connection into a temporary sandbox, verifies that the fix restores every metric, destroys the clone, and proves via SHA-256 hashes that the live system was never touched.

---
## What the Prototype Does

1. **Observe & Detect (`core/detector.py`)**
   * Reads the live 3-stage payment pipeline (`raw_payments → stg_payments → mart_merchant_summary`) via Polars in read-only mode.
   * Tracks rolling batch baselines (row volume, null rate, duplicate rate, freshness lag) and emits typed Pydantic `AbnormalSignal` alerts on breach.

2. **Read-Only Root Cause Diagnosis (`agents/crew_agents.py`)**
   * **Agent 1 (Investigator):** Queries only 4 guarded read-only tools (`get_lineage`, `query_db_readonly`, `search_logs_readonly`, `get_recent_deployments`).
   * **Agent 2 (Diagnostician, `tools=[]`):** Produces a structured `DiagnosisReport` with **What**, **Where**, **Why**, verbatim evidence excerpts, ruled-out hypotheses, and a **deterministic confidence score** calibrated against audit-verified sources:
     * `≥ 3 sources` → **High (`85% – 96%`)**
     * `2 sources` → **Medium (`65% – 84%`)**
     * `1 source` → **Low (`35% – 64%`)**
     * `0 sources` → **Low (`15% – 34%`)**

3. **Remediation Package + Shadow Snapshot Dry-Run (`core/dryrun_sandbox.py`)**
   * **Agent 3 (Remediation Architect, `tools=[]`):** Generates a proposal-only remediation plan containing ordered human steps, patch diff preview, **Risks & Mitigations**, **Impact Assessment**, **Validation Approach**, and **Rollback Considerations**.
   * **Shadow Dry-Run Sandbox:** Clones `platform.db` using SQLite's read-only URI (`?mode=ro`) into an ephemeral OS temp directory, replays the fix on the clone, verifies 5 quantitative assertions (row counts, null rate `< 1%`, `0%` duplicates, revenue reconciliation, live DB hash match), and deletes the clone immediately.

4. **Hard Stop at Human Approval Gate (`app.py`)**
   * Always terminates with `changes_applied = False` and `stopped_at_human_gate = True`.
   * Displays a **Before vs. After SHA-256 Integrity Table** across all 4 investigated surfaces (`platform.db`, `lineage.json`, `etl_logs.jsonl`, `deployments.json`).
   * Lets reviewers log decisions (`APPROVED_FOR_MANUAL_EXECUTION`, `CHANGES_REQUESTED`, `REJECTED`) to a separate `approval_decisions.jsonl` ledger and export the full **Approval Package** (`.json`), **CAB Brief** (`.md`), and **Audit Trail** (`.json`).

---
## Demo
https://drive.google.com/file/d/1U7h8_hw4_ADWDRLcfoWjOzBnc0DHsBEC/view?usp=sharing

## End-to-End Agentic Workflow

<img width="600" height="480" alt="image" src="https://github.com/user-attachments/assets/96ba45ea-e114-4c01-854e-eecb7cb34786" />

## Authors

Kiruthika C G ,Visagan G


