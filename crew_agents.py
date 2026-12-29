from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from typing import Any

from crewai import Agent, Crew, LLM, Process, Task
from dotenv import load_dotenv

from core.dryrun_sandbox import run_shadow_dryrun
from core.readonly_tools import (
    READONLY_TOOLS,
    clear_audit_log,
    compare_platform_snapshots,
    get_audit_log,
    snapshot_platform_hashes,
)
from core.schemas import (
    AbnormalSignal,
    ApprovalPackage,
    DiagnosisReport,
    DryRunReport,
    EvidenceItem,
    ImpactAssessment,
    IntegrityCheckItem,
    RemediationRecommendation,
    RiskItem,
    RollbackPlan,
    ValidationPlan,
)

load_dotenv()

DEFAULT_GEMINI_MODEL = os.getenv("LLM_MODEL", "gemini/gemini-3.5-flash-lite")

TOOL_TO_SOURCE = {
    "query_db_readonly": "database",
    "search_logs_readonly": "logs",
    "get_lineage": "lineage",
    "get_recent_deployments": "deployments",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _build_llm(temperature: float = 0.1) -> LLM | None:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return None
    return LLM(
        model=DEFAULT_GEMINI_MODEL,
        api_key=api_key,
        temperature=temperature,
    )


# ---------------------------------------------------------------------------
# Legacy Static Dataset Quality Crew (Preserved for compatibility)
# ---------------------------------------------------------------------------

def analyze_quality(scores, overall_score):
    llm = _build_llm(temperature=0.2)
    if llm is None:
        return "AI API key not configured. Please add GEMINI_API_KEY to .env."

    analyst = Agent(
        role="Data Quality Analyst",
        goal="Identify weak data quality dimensions",
        backstory="You are an expert in payment data quality and financial analytics.",
        llm=llm,
        verbose=False,
    )
    advisor = Agent(
        role="Data Quality Improvement Advisor",
        goal="Recommend practical data quality improvements",
        backstory="You help fintech companies improve transaction data reliability.",
        llm=llm,
        verbose=False,
    )
    analysis_task = Task(
        description=(
            f"Analyze these payment data quality scores:\n"
            f"Overall score: {overall_score}\nDimension scores: {scores}\n"
            "Identify the weakest dimensions using only the provided scores."
        ),
        expected_output="A concise analysis of dataset quality and weak dimensions.",
        agent=analyst,
    )
    recommendation_task = Task(
        description=(
            "Based on the analyst's findings, recommend practical improvements, "
            "explain why they matter, and suggest preventive validation rules."
        ),
        expected_output="A clear list of practical data quality recommendations.",
        agent=advisor,
        context=[analysis_task],
    )
    crew = Crew(
        agents=[analyst, advisor],
        tasks=[analysis_task, recommendation_task],
        process=Process.sequential,
        verbose=False,
    )
    return str(crew.kickoff())


# ---------------------------------------------------------------------------
# JSON Extraction, Normalization & Confidence Calibration Helpers
# ---------------------------------------------------------------------------

def _get_task_raw(task: Task, fallback: str = "") -> str:
    output = getattr(task, "output", None)
    raw = getattr(output, "raw", None)
    if raw is not None and str(raw).strip():
        return str(raw)
    return fallback


def _extract_json_block(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _as_str_list(val: Any) -> list[str]:
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, str) and val.strip():
        return [val.strip()]
    return []


def _normalize_severity(val: Any, default: str = "Medium") -> str:
    text = str(val or default).strip().capitalize()
    if text in {"High", "Medium", "Low"}:
        return text
    if "high" in text.lower() or "crit" in text.lower():
        return "High"
    if "low" in text.lower():
        return "Low"
    return default


def _normalize_diagnosis_payload(parsed: dict[str, Any], signal_id: str) -> dict[str, Any]:
    parsed.setdefault("signal_id", signal_id)
    valid_sources = {"database", "logs", "lineage", "deployments"}
    normalized_evidence: list[dict[str, Any]] = []

    for item in parsed.get("supporting_evidence", []) or []:
        if not isinstance(item, dict):
            continue
        raw_src = str(item.get("source", "database")).strip().lower()
        if raw_src not in valid_sources:
            if "log" in raw_src:
                raw_src = "logs"
            elif "deploy" in raw_src or "commit" in raw_src or "config" in raw_src:
                raw_src = "deployments"
            elif "lineage" in raw_src or "dag" in raw_src:
                raw_src = "lineage"
            else:
                raw_src = "database"
        normalized_evidence.append(
            {
                "source": raw_src,
                "timestamp": str(item.get("timestamp", "N/A")),
                "tool_call": str(item.get("tool_call", "read-only lookup")),
                "raw_excerpt": str(item.get("raw_excerpt", "")),
            }
        )

    parsed["supporting_evidence"] = normalized_evidence
    parsed["confidence_level"] = _normalize_severity(parsed.get("confidence_level", "Medium"))
    try:
        score = float(parsed.get("confidence_score", 0.7))
        if score > 1.0:
            score /= 100.0
        parsed["confidence_score"] = min(max(score, 0.0), 1.0)
    except (TypeError, ValueError):
        parsed["confidence_score"] = 0.5

    parsed["ruled_out_hypotheses"] = _as_str_list(parsed.get("ruled_out_hypotheses"))
    return parsed


def _normalize_remediation_payload(parsed: dict[str, Any]) -> dict[str, Any]:
    risks_out: list[dict[str, Any]] = []
    for item in parsed.get("risks", []) or []:
        if isinstance(item, dict):
            risks_out.append(
                {
                    "risk": str(item.get("risk", "Operational regression during fix rollout")),
                    "severity": _normalize_severity(item.get("severity", "Medium")),
                    "mitigation": str(item.get("mitigation", "Validate in staging and monitor closely post-release.")),
                }
            )
        elif isinstance(item, str) and item.strip():
            risks_out.append(
                {
                    "risk": item.strip(),
                    "severity": "Medium",
                    "mitigation": "Review during change approval before manual execution.",
                }
            )

    raw_impact = parsed.get("impact") if isinstance(parsed.get("impact"), dict) else {}
    raw_val = parsed.get("validation_approach") if isinstance(parsed.get("validation_approach"), dict) else {}
    raw_rb = parsed.get("rollback_considerations") if isinstance(parsed.get("rollback_considerations"), dict) else {}

    return {
        "summary": str(parsed.get("summary", "Human-approved remediation plan for the diagnosed root cause.")),
        "target_component": str(parsed.get("target_component", "See diagnosis origin component")),
        "proposed_steps": _as_str_list(parsed.get("proposed_steps")),
        "proposed_patch_preview": str(parsed.get("proposed_patch_preview", "# PROPOSAL ONLY — Review before applying")),
        "risks": risks_out,
        "impact": {
            "affected_systems": _as_str_list(raw_impact.get("affected_systems")),
            "estimated_downtime": str(raw_impact.get("estimated_downtime", "Minimal (< 5 min rolling deploy)")),
            "data_backfill_scope": str(raw_impact.get("data_backfill_scope", "Affected batch only")),
            "business_impact": str(raw_impact.get("business_impact", "Temporary metric inaccuracy until backfill completes.")),
        },
        "validation_approach": {
            "pre_change_checks": _as_str_list(raw_val.get("pre_change_checks")),
            "post_change_checks": _as_str_list(raw_val.get("post_change_checks")),
            "success_criteria": str(raw_val.get("success_criteria", "All monitored KPIs return within rolling baselines.")),
        },
        "rollback_considerations": {
            "rollback_triggers": _as_str_list(raw_rb.get("rollback_triggers")),
            "rollback_steps": _as_str_list(raw_rb.get("rollback_steps")),
            "data_recovery_notes": str(raw_rb.get("data_recovery_notes", "Preserve raw_payments untouched so batches can be safely replayed.")),
            "estimated_rollback_time": str(raw_rb.get("estimated_rollback_time", "5-10 minutes")),
        },
        "fallback_template_used": False,
    }


def _calibrate_confidence(
    report: DiagnosisReport,
    audit_entries: list[dict[str, Any]],
) -> DiagnosisReport:
    """
    Cross-checks cited evidence sources against ALLOWED read-only tool calls in the audit log
    so uncited or unqueried sources cannot inflate the calibrated confidence band.
    """
    actually_queried_sources = {
        TOOL_TO_SOURCE[e["tool_name"]]
        for e in audit_entries
        if e.get("status") == "ALLOWED" and e.get("tool_name") in TOOL_TO_SOURCE
    }
    cited_sources = {ev.source for ev in report.supporting_evidence if ev.raw_excerpt.strip()}
    verified = sorted(cited_sources & actually_queried_sources)

    allowed_calls = [e for e in audit_entries if e.get("status") == "ALLOWED"]
    blocked_calls = [e for e in audit_entries if e.get("status") == "BLOCKED"]

    count = len(verified)
    if count >= 3:
        min_c, max_c, level = 0.85, 0.96, "High"
    elif count == 2:
        min_c, max_c, level = 0.65, 0.84, "Medium"
    elif count == 1:
        min_c, max_c, level = 0.35, 0.64, "Low"
    else:
        min_c, max_c, level = 0.15, 0.34, "Low"

    calibrated = round(min(max(report.confidence_score, min_c), max_c), 2)
    report.confidence_score = calibrated
    report.confidence_level = level
    report.verified_sources = verified
    report.tool_calls_executed = len(allowed_calls)
    report.read_only_verified = all(e.get("access_mode") == "READ_ONLY" for e in audit_entries) and (
        len(blocked_calls) == 0 or all(e.get("status") == "BLOCKED" for e in blocked_calls)
    )
    report.confidence_rationale = (
        f"Calibrated to {level} ({calibrated:.2f}) from {count} audit-verified independent "
        f"read-only source(s): {', '.join(verified) or 'none'}. {report.confidence_rationale}"
    )
    return report


def _build_fallback_remediation(signal: AbnormalSignal, diagnosis: DiagnosisReport) -> RemediationRecommendation:
    """Fallback governance plan used only if LLM output fails JSON schema parsing."""
    b = signal.batch_id
    if signal.metric_name == "null_amount_pct":
        return RemediationRecommendation(
            summary="Update stg_payments_transform to read both 'txn_amount' (v2.4) and legacy 'amount' (v2.3), then replay the affected batch.",
            target_component="stg_payments_transform",
            proposed_steps=[
                "Confirm schema contract change with checkout-platform owners before editing staging SQL.",
                "Patch staging mapping to use COALESCE(txn_amount, amount) with a non-null contract test.",
                f"Run targeted dry-run replay for batch_id={b} in staging and compare merchant totals.",
                "After approval, deploy transform update and backfill stg_payments and mart_merchant_summary for the affected batch.",
            ],
            proposed_patch_preview=(
                "-- PROPOSAL ONLY (NOT APPLIED)\n"
                "- SELECT batch_id, txn_id, amount FROM raw_payments\n"
                "+ SELECT batch_id, txn_id, COALESCE(txn_amount, amount) AS amount FROM raw_payments"
            ),
            risks=[
                RiskItem(
                    risk="Double-counting rows if replay runs without replacing the affected batch partition atomically.",
                    severity="High",
                    mitigation=f"Wrap batch_id={b} replacement inside an idempotent transaction keyed on (batch_id, txn_id).",
                ),
                RiskItem(
                    risk="Currency or unit mismatch between legacy 'amount' and v2.4 'txn_amount'.",
                    severity="Medium",
                    mitigation="Sample 20 records comparing raw payload units against historical batch averages.",
                ),
            ],
            impact=ImpactAssessment(
                affected_systems=["stg_payments", "mart_merchant_summary", "executive_revenue_dashboard"],
                estimated_downtime="None for raw ingestion; ~2-5 min refresh window for mart table",
                data_backfill_scope=f"batch_id={b} only (~120 rows in stg_payments)",
                business_impact="Restores accurate merchant transaction totals and clears the false revenue drop on executive dashboards.",
            ),
            validation_approach=ValidationPlan(
                pre_change_checks=[
                    f"SELECT raw_payload_schema, COUNT(*) FROM raw_payments WHERE batch_id={b} GROUP BY 1;",
                    "Verify unit tests pass for both v2.3 and v2.4 payload fixtures.",
                ],
                post_change_checks=[
                    f"SELECT COUNT(*), SUM(CASE WHEN amount IS NULL THEN 1 ELSE 0 END) FROM stg_payments WHERE batch_id={b};",
                    f"SELECT SUM(null_amount_count), SUM(total_amount) FROM mart_merchant_summary WHERE batch_id={b};",
                ],
                success_criteria=f"null_amount_pct < 1.0% on batch_id={b} and total_amount reconciles with raw sum within 0.01.",
            ),
            rollback_considerations=RollbackPlan(
                rollback_triggers=[
                    "Null rate stays > 2.0% after staging replay.",
                    "Aggregate revenue shifts > 15% from baseline.",
                    "Staging job throws schema/type cast errors.",
                ],
                rollback_steps=[
                    "Revert stg_payments_transform to previous commit SHA.",
                    "Restore pre-backfill mart_merchant_summary snapshot for the affected batch.",
                    "Coordinate with checkout-platform to pause v2.4 rollout if field semantics changed.",
                ],
                data_recovery_notes="raw_payments remains untouched and serves as the replay source.",
                estimated_rollback_time="5 minutes",
            ),
            fallback_template_used=True,
        )

    if signal.metric_name == "volume_and_duplicate_pct":
        return RemediationRecommendation(
            summary="Re-enable idempotency_key_check in payment_ingest_service, tighten retry limits, and deduplicate the affected batch downstream.",
            target_component="payment_ingest_service",
            proposed_steps=[
                "Restore idempotency_key_check=true and reduce max_retries with exponential backoff.",
                "Confirm consumer group lag stabilizes without duplicate emissions in staging.",
                f"Recompute stg_payments and mart_merchant_summary for batch_id={b} using DISTINCT txn_id.",
            ],
            proposed_patch_preview=(
                "# PROPOSAL ONLY (NOT APPLIED)\n"
                "- idempotency_key_check: false\n"
                "+ idempotency_key_check: true\n"
                "- max_retries: 5\n"
                "+ max_retries: 2"
            ),
            risks=[
                RiskItem(
                    risk="Slightly higher consumer latency when dedup cache is re-enabled.",
                    severity="Medium",
                    mitigation="Right-size dedup cache and watch ingestion p95 duration for 15 minutes.",
                ),
                RiskItem(
                    risk="Dropping legitimate transactions if dedup key scope omits merchant or batch context.",
                    severity="High",
                    mitigation="Verify global txn_id uniqueness before enforcing deduplication constraints.",
                ),
            ],
            impact=ImpactAssessment(
                affected_systems=["payment_ingest_service", "raw_payments", "stg_payments", "mart_merchant_summary"],
                estimated_downtime="< 1 min rolling config reload",
                data_backfill_scope=f"Deduplicate batch_id={b} (~180 raw rows to ~120 unique txns)",
                business_impact="Corrects inflated transaction counts and overstated merchant revenue reporting.",
            ),
            validation_approach=ValidationPlan(
                pre_change_checks=[f"SELECT COUNT(*), COUNT(DISTINCT txn_id) FROM raw_payments WHERE batch_id={b};"],
                post_change_checks=[
                    f"SELECT COUNT(*), COUNT(DISTINCT txn_id) FROM stg_payments WHERE batch_id={b};",
                    f"SELECT SUM(txn_count), SUM(total_amount) FROM mart_merchant_summary WHERE batch_id={b};",
                ],
                success_criteria="duplicate_pct = 0.0% on the next batch and mart_txn_count returns near baseline (~120 rows/batch).",
            ),
            rollback_considerations=RollbackPlan(
                rollback_triggers=[
                    "Ingestion failure rate > 1% after re-enabling dedup check.",
                    "Consumer lag exceeds 300s SLA.",
                ],
                rollback_steps=[
                    "Revert payment_ingest_service config commit.",
                    "Scale dedup store horizontally before retrying rollout.",
                ],
                data_recovery_notes="Keep raw_payments append-only for audit; isolate dedup cleanup in staging/mart layers.",
                estimated_rollback_time="5 minutes",
            ),
            fallback_template_used=True,
        )

    return RemediationRecommendation(
        summary="Restore DB connection pool sizing and query timeout in stg_payments_transform, then replay the stalled batch into mart_merchant_summary.",
        target_component="stg_payments_transform",
        proposed_steps=[
            "Restore max_connections from 1 to 20 and query_timeout_ms from 50 to 5000.",
            "Perform a staggered restart of stg_payments_transform workers and confirm healthy DB pool acquisition.",
            f"Replay batch_id={b} through stg_payments_transform followed by mart_merchant_summary_job.",
        ],
        proposed_patch_preview=(
            "# PROPOSAL ONLY (NOT APPLIED)\n"
            "- max_connections: 1\n"
            "+ max_connections: 20\n"
            "- query_timeout_ms: 50\n"
            "+ query_timeout_ms: 5000"
        ),
        risks=[
            RiskItem(
                risk="Connection spike against the database if all workers restart simultaneously.",
                severity="Medium",
                mitigation="Use staggered rolling restart and cap pool burst limit per pod.",
            ),
            RiskItem(
                risk="Repeated freshness alerts while the stalled backlog drains.",
                severity="Low",
                mitigation="Replay sequentially and verify lag drops below 300s.",
            ),
        ],
        impact=ImpactAssessment(
            affected_systems=["stg_payments_transform", "stg_payments", "mart_merchant_summary_job", "mart_merchant_summary"],
            estimated_downtime="No ingestion loss; ~3-5 min recovery for staging and mart refresh",
            data_backfill_scope=f"Replay skipped batch_id={b} (~120 rows already present in raw_payments)",
            business_impact="Brings executive dashboard freshness back within the 300s SLA.",
        ),
        validation_approach=ValidationPlan(
            pre_change_checks=[f"SELECT job_name, status, rows_out FROM pipeline_runs WHERE batch_id={b};"],
            post_change_checks=[
                f"SELECT job_name, status, duration_ms FROM pipeline_runs WHERE batch_id={b};",
                f"SELECT COUNT(*), MAX(updated_at) FROM mart_merchant_summary WHERE batch_id={b};",
            ],
            success_criteria="pipeline_runs reports SUCCESS for STG and MART; freshness lag <= 300s.",
        ),
        rollback_considerations=RollbackPlan(
            rollback_triggers=[
                "DB CPU/memory saturation > 85% after raising max_connections.",
                "Recurring ConnectionPoolExhaustedError logs.",
            ],
            rollback_steps=[
                "Step down max_connections gradually (20 -> 10) while retaining timeout=5000ms.",
                "Throttle non-critical batch consumers if DB contention persists.",
            ],
            data_recovery_notes="Raw rows remain intact in raw_payments; replay is restartable.",
            estimated_rollback_time="5-10 minutes",
        ),
        fallback_template_used=True,
    )


# ---------------------------------------------------------------------------
# Level 02 Pipeline: Detect -> Diagnose -> Remediate -> Shadow Dry-Run -> Gate
# ---------------------------------------------------------------------------

def run_rca_and_approval_package(
    signal: AbnormalSignal,
) -> tuple[ApprovalPackage, list[dict[str, Any]]]:
    """
    Executes the 3-agent sequential read-only workflow + ephemeral Shadow Snapshot Dry-Run
    and stops at the Human Approval Gate.
    Invariants:
      - No write tools exist on any agent.
      - Agents 2 and 3 have tools=[].
      - Shadow dry-run clones platform.db via ?mode=ro into an ephemeral temp dir and deletes it.
      - SHA-256 snapshot hashes compare all 4 investigated surfaces before and after execution.
      - ApprovalPackage always returns changes_applied=False and stopped_at_human_gate=True.
    """
    clear_audit_log()
    hashes_before = snapshot_platform_hashes()
    pkg_id = f"CHG-B{signal.batch_id}-{datetime.now(timezone.utc).strftime('%H%M%S')}"
    llm = _build_llm(temperature=0.1)

    if llm is None:
        dry_run_report: DryRunReport | None = None
        try:
            dry_run_report = run_shadow_dryrun(signal)
        except Exception:
            dry_run_report = None

        audit_entries = get_audit_log()
        hashes_after = snapshot_platform_hashes()
        checks, ok = compare_platform_snapshots(hashes_before, hashes_after)
        empty_diag = DiagnosisReport(
            signal_id=signal.signal_id,
            what_went_wrong="GEMINI_API_KEY is not configured.",
            where="Environment configuration (.env)",
            why="Cannot run CrewAI agents without GEMINI_API_KEY.",
            confidence_score=0.0,
            confidence_level="Low",
            confidence_rationale="Skipped agent execution due to missing API key.",
        )
        return (
            ApprovalPackage(
                package_id=pkg_id,
                created_at=_utc_now(),
                status="AWAITING_HUMAN_APPROVAL",
                changes_applied=False,
                stopped_at_human_gate=True,
                integrity_checks=[IntegrityCheckItem(**c) for c in checks],
                integrity_verified=ok,
                db_sha256_before=hashes_before["sqlite:platform.db"],
                db_sha256_after=hashes_after["sqlite:platform.db"],
                signal=signal,
                diagnosis=empty_diag,
                remediation=_build_fallback_remediation(signal, empty_diag),
                dry_run=dry_run_report,
                read_only_audit_count=sum(1 for e in audit_entries if e.get("status") == "ALLOWED"),
                read_only_blocked_count=sum(1 for e in audit_entries if e.get("status") == "BLOCKED"),
            ),
            audit_entries,
        )

    investigator = Agent(
        role="Read-Only Data Platform Investigator",
        goal=(
            "Trace an abnormal live data platform signal upstream across lineage, read-only SQL tables, "
            "structured ETL logs, and recent deployments to collect verbatim corroborating evidence."
        ),
        backstory=(
            "You are a senior Data Reliability Engineer specializing in read-only forensics. "
            "Do not assume the symptom table is the origin; inspect lineage, compare raw, staging, "
            "and mart tables with SELECT queries, search WARN/ERROR logs, and check recent deployments."
        ),
        tools=READONLY_TOOLS,
        llm=llm,
        verbose=True,
        allow_delegation=False,
        max_iter=6,
    )

    diagnostician = Agent(
        role="Evidence-Backed Root Cause Diagnostician",
        goal=(
            "Synthesize the investigator's verbatim tool outputs into a strict JSON DiagnosisReport stating "
            "WHAT went wrong, WHERE it originated, WHY it happened, ruled-out hypotheses, and exact evidence."
        ),
        backstory=(
            "You are a forensic incident commander. Ground every claim directly in verbatim SQL rows, "
            "log lines, lineage nodes, or deployment diffs collected by the investigator. Do not invent data."
        ),
        tools=[],
        llm=llm,
        verbose=True,
        allow_delegation=False,
        max_iter=2,
    )

    remediation_architect = Agent(
        role="Remediation & Change Governance Architect",
        goal=(
            "Draft a safe, human-executable remediation recommendation and approval package covering "
            "proposed fix steps, patch diff preview, risks & mitigations, impact assessment, "
            "validation approach, and rollback considerations — without applying any changes."
        ),
        backstory=(
            "You are a Principal SRE and Change Advisory Board (CAB) architect. You prepare actionable "
            "remediation proposals solely for human approval. You have no execution tools and stop at "
            "the human approval gate."
        ),
        tools=[],
        llm=llm,
        verbose=True,
        allow_delegation=False,
        max_iter=2,
    )

    prev_batch = max(1, signal.batch_id - 1)

    investigate_task = Task(
        description=(
            f"An abnormal signal fired on the live payment data platform:\n"
            f"{signal.model_dump_json(indent=2)}\n\n"
            "Execute a systematic READ-ONLY investigation using your tools:\n"
            "1. Call `get_lineage` to inspect upstream dependencies of `mart_merchant_summary`.\n"
            "2. Call `query_db_readonly` to inspect `pipeline_runs`, `raw_payments`, `stg_payments`, and "
            f"`mart_merchant_summary` for batch_id={signal.batch_id} vs baseline batch_id={prev_batch}.\n"
            "3. Call `search_logs_readonly` for WARN/ERROR entries or logs matching this batch_id.\n"
            "4. Call `get_recent_deployments` to check if a recent config, schema, or code deployment triggered the issue.\n\n"
            "Return a structured evidence dossier listing exact tool calls and verbatim excerpts from every source checked."
        ),
        expected_output=(
            "A complete evidence dossier listing exact read-only queries/filters executed and verbatim excerpts "
            "from lineage, database tables, ETL logs, and recent deployments."
        ),
        agent=investigator,
    )

    diagnose_task = Task(
        description=(
            f"Using ONLY the investigator's evidence dossier for signal_id='{signal.signal_id}', output ONLY a valid JSON object:\n"
            "{\n"
            f'  "signal_id": "{signal.signal_id}",\n'
            '  "what_went_wrong": "concise summary of the failure",\n'
            '  "where": "exact upstream service, job, or table where the root cause originated",\n'
            '  "why": "step-by-step causal chain from root cause -> propagation -> downstream symptom",\n'
            '  "confidence_score": 0.90,\n'
            '  "confidence_level": "High",\n'
            '  "confidence_rationale": "why this confidence level is justified",\n'
            '  "supporting_evidence": [\n'
            "    {\n"
            '      "source": "database",\n'
            '      "timestamp": "ISO timestamp or N/A",\n'
            '      "tool_call": "exact SQL query or tool filter used",\n'
            '      "raw_excerpt": "verbatim row, log line, or deployment diff"\n'
            "    }\n"
            "  ],\n"
            '  "ruled_out_hypotheses": ["at least 2 plausible alternatives ruled out by the evidence"]\n'
            "}\n"
            'Allowed `source` values: "database", "logs", "lineage", "deployments". '
            "Include at least 3 evidence items across distinct sources when available."
        ),
        expected_output="A single valid JSON object conforming to DiagnosisReport.",
        agent=diagnostician,
        context=[investigate_task],
    )

    remediate_task = Task(
        description=(
            f"Based strictly on the verified investigation dossier and diagnosis for signal_id='{signal.signal_id}' "
            f"(batch_id={signal.batch_id}), prepare a human-approval Remediation Recommendation.\n"
            "Do NOT claim any change was applied — this is strictly a PROPOSAL awaiting the Human Approval Gate.\n"
            "Output ONLY a valid JSON object matching this exact schema:\n"
            "{\n"
            '  "summary": "concise summary of the proposed remediation",\n'
            '  "target_component": "exact service/job/config to change",\n'
            '  "proposed_steps": ["ordered human-executable step 1", "step 2", "step 3"],\n'
            '  "proposed_patch_preview": "compact SQL/YAML/code diff prefixed with PROPOSAL ONLY (NOT APPLIED)",\n'
            '  "risks": [\n'
            '    {"risk": "specific risk", "severity": "High", "mitigation": "concrete mitigation"}\n'
            "  ],\n"
            '  "impact": {\n'
            '    "affected_systems": ["table or service"],\n'
            '    "estimated_downtime": "e.g., None / < 2 min rolling reload",\n'
            '    "data_backfill_scope": "exact batch_id and approximate row scope",\n'
            '    "business_impact": "impact on revenue metrics, SLAs, or dashboards"\n'
            "  },\n"
            '  "validation_approach": {\n'
            '    "pre_change_checks": ["read-only check before applying"],\n'
            '    "post_change_checks": ["exact SELECT query verifying fix after manual rollout"],\n'
            '    "success_criteria": "measurable pass condition"\n'
            "  },\n"
            '  "rollback_considerations": {\n'
            '    "rollback_triggers": ["metric or error mandating revert"],\n'
            '    "rollback_steps": ["ordered revert step 1", "step 2"],\n'
            '    "data_recovery_notes": "how raw data supports safe recovery",\n'
            '    "estimated_rollback_time": "e.g., 5 minutes"\n'
            "  }\n"
            "}\n"
            "Include at least 2 risks, 2 pre/post validation checks, and 2 rollback triggers."
        ),
        expected_output="A single valid JSON object conforming to RemediationRecommendation.",
        agent=remediation_architect,
        context=[investigate_task, diagnose_task],
    )

    crew = Crew(
        agents=[investigator, diagnostician, remediation_architect],
        tasks=[investigate_task, diagnose_task, remediate_task],
        process=Process.sequential,
        verbose=True,
    )

    crew_result = crew.kickoff()

    # Parse Task 2 (DiagnosisReport) using pre-dry-run audit log for strict calibration
    diag_raw = _get_task_raw(diagnose_task)
    pre_dryrun_audit = get_audit_log()
    try:
        diag_parsed = _extract_json_block(diag_raw)
        diag_norm = _normalize_diagnosis_payload(diag_parsed, signal.signal_id)
        diagnosis = DiagnosisReport.model_validate(diag_norm)
    except Exception as exc:
        diagnosis = DiagnosisReport(
            signal_id=signal.signal_id,
            what_went_wrong=signal.summary,
            where="See raw investigation output",
            why=diag_raw[:1200] or "Unable to parse diagnosis JSON.",
            confidence_score=0.5,
            confidence_level="Low",
            confidence_rationale=f"Diagnosis JSON fallback triggered ({exc}).",
            supporting_evidence=[
                EvidenceItem(
                    source="database",
                    timestamp=signal.detected_at,
                    tool_call="auto-audit",
                    raw_excerpt=f"Executed {len(pre_dryrun_audit)} read-only tool call(s).",
                )
            ],
            ruled_out_hypotheses=["Automatic JSON parsing fell back; review audit trail."],
        )

    diagnosis = _calibrate_confidence(diagnosis, pre_dryrun_audit)

    # Parse Task 3 (RemediationRecommendation)
    rem_raw = _get_task_raw(remediate_task, str(getattr(crew_result, "raw", crew_result)))
    try:
        rem_parsed = _extract_json_block(rem_raw)
        rem_norm = _normalize_remediation_payload(rem_parsed)
        remediation = RemediationRecommendation.model_validate(rem_norm)
    except Exception:
        remediation = _build_fallback_remediation(signal, diagnosis)

    # Run isolated Shadow Snapshot Dry-Run on ephemeral ?mode=ro clone (zero live writes)
    try:
        dry_run_report = run_shadow_dryrun(signal)
    except Exception:
        dry_run_report = None

    # Capture complete audit trail + post-run cryptographic SHA-256 verification
    audit_entries = get_audit_log()
    hashes_after = snapshot_platform_hashes()
    integrity_checks_raw, integrity_ok = compare_platform_snapshots(hashes_before, hashes_after)

    allowed_count = sum(1 for e in audit_entries if e.get("status") == "ALLOWED")
    blocked_count = sum(1 for e in audit_entries if e.get("status") == "BLOCKED")

    package = ApprovalPackage(
        package_id=pkg_id,
        created_at=_utc_now(),
        status="AWAITING_HUMAN_APPROVAL",
        changes_applied=False,
        stopped_at_human_gate=True,
        integrity_checks=[IntegrityCheckItem(**c) for c in integrity_checks_raw],
        integrity_verified=integrity_ok,
        db_sha256_before=hashes_before["sqlite:platform.db"],
        db_sha256_after=hashes_after["sqlite:platform.db"],
        signal=signal,
        diagnosis=diagnosis,
        remediation=remediation,
        dry_run=dry_run_report,
        read_only_audit_count=allowed_count,
        read_only_blocked_count=blocked_count,
    )
    return package, audit_entries


def run_rca_investigation(signal: AbnormalSignal) -> tuple[DiagnosisReport, list[dict[str, Any]]]:
    """Backward-compatible helper returning (DiagnosisReport, audit_entries)."""
    package, audit_entries = run_rca_and_approval_package(signal)
    return package.diagnosis, audit_entries
