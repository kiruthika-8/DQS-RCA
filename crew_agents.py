from __future__ import annotations

import json
import os
import re
from typing import Any

from crewai import Agent, Crew, LLM, Process, Task
from dotenv import load_dotenv

from core.readonly_tools import READONLY_TOOLS, clear_audit_log, get_audit_log
from core.schemas import AbnormalSignal, DiagnosisReport, EvidenceItem

load_dotenv()

DEFAULT_GEMINI_MODEL = os.getenv("LLM_MODEL", "gemini/gemini-3.5-flash-lite")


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
# Original Static Dataset Quality Crew (Preserved for Legacy Tab)
# ---------------------------------------------------------------------------

def analyze_quality(scores, overall_score):
    llm = _build_llm(temperature=0.2)
    if llm is None:
        return (
            "AI API key not configured. "
            "Please add GEMINI_API_KEY to .env."
        )

    analyst = Agent(
        role="Data Quality Analyst",
        goal="Identify weak data quality dimensions",
        backstory=(
            "You are an expert in payment "
            "data quality and financial analytics."
        ),
        llm=llm,
        verbose=False,
    )

    advisor = Agent(
        role="Data Quality Improvement Advisor",
        goal="Recommend practical data quality improvements",
        backstory=(
            "You help fintech companies "
            "improve transaction data reliability."
        ),
        llm=llm,
        verbose=False,
    )

    analysis_task = Task(
        description=f"""
        Analyze these payment data quality scores:

        Overall score: {overall_score}

        Dimension scores: {scores}

        Identify the weakest dimensions.

        Explain the issues using only the provided scores.
        Do not invent transaction-level findings.
        """,
        expected_output=(
            "A concise analysis of dataset quality "
            "and weak dimensions."
        ),
        agent=analyst,
    )

    recommendation_task = Task(
        description="""
        Based on the previous analyst's findings:

        1. Recommend practical improvements.
        2. Explain why they matter.
        3. Suggest preventive validation rules.

        Do not claim that records have been corrected.
        """,
        expected_output=(
            "A clear list of practical "
            "data quality recommendations."
        ),
        agent=advisor,
        context=[analysis_task],
    )

    crew = Crew(
        agents=[analyst, advisor],
        tasks=[analysis_task, recommendation_task],
        process=Process.sequential,
        verbose=False,
    )

    result = crew.kickoff()
    return str(result)


# ---------------------------------------------------------------------------
# Level 01 Read-Only Root Cause Analysis (RCA) Agentic Workflow
# ---------------------------------------------------------------------------

def _extract_json_block(raw_text: str) -> dict[str, Any]:
    """Safely extracts JSON from LLM output even if wrapped in markdown fences."""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        brace_match = re.search(r"(\{.*\})", cleaned, re.DOTALL)
        if brace_match:
            cleaned = brace_match.group(1)
    return json.loads(cleaned)


def _normalize_report_payload(parsed: dict[str, Any], signal_id: str) -> dict[str, Any]:
    """Normalizes minor LLM formatting variations before Pydantic validation."""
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

    level_raw = str(parsed.get("confidence_level", "Medium")).strip().capitalize()
    if level_raw not in {"High", "Medium", "Low"}:
        level_raw = "Medium"
    parsed["confidence_level"] = level_raw

    try:
        score = float(parsed.get("confidence_score", 0.7))
        if score > 1.0:
            score = score / 100.0
        parsed["confidence_score"] = min(max(score, 0.0), 1.0)
    except (TypeError, ValueError):
        parsed["confidence_score"] = 0.5

    ruled_out = parsed.get("ruled_out_hypotheses", [])
    if isinstance(ruled_out, str):
        parsed["ruled_out_hypotheses"] = [ruled_out]
    elif isinstance(ruled_out, list):
        parsed["ruled_out_hypotheses"] = [str(x) for x in ruled_out]
    else:
        parsed["ruled_out_hypotheses"] = []

    return parsed


def _calibrate_confidence(
    report: DiagnosisReport,
    audit_entries: list[dict[str, Any]],
) -> DiagnosisReport:
    """
    Deterministic confidence calibration anchored to the number of independent
    read-only systems corroborated (database, logs, lineage, deployments).
    """
    distinct_sources = {
        ev.source for ev in report.supporting_evidence if ev.raw_excerpt.strip()
    }
    allowed_calls = [e for e in audit_entries if e.get("status") == "ALLOWED"]
    blocked_calls = [e for e in audit_entries if e.get("status") == "BLOCKED"]

    source_count = len(distinct_sources)
    if source_count >= 3:
        min_c, max_c, level = 0.85, 0.96, "High"
    elif source_count == 2:
        min_c, max_c, level = 0.65, 0.84, "Medium"
    elif source_count == 1:
        min_c, max_c, level = 0.35, 0.64, "Low"
    else:
        min_c, max_c, level = 0.15, 0.34, "Low"

    calibrated = round(min(max(report.confidence_score, min_c), max_c), 2)
    report.confidence_score = calibrated
    report.confidence_level = level
    report.tool_calls_executed = len(allowed_calls)
    report.read_only_verified = len(blocked_calls) == 0 or all(
        e.get("access_mode") == "READ_ONLY" for e in audit_entries
    )
    report.confidence_rationale = (
        f"Calibrated to {level} ({calibrated:.2f}) from {source_count} independent read-only "
        f"evidence source(s): {', '.join(sorted(distinct_sources)) or 'none'}. "
        f"{report.confidence_rationale}"
    )
    return report


def run_rca_investigation(
    signal: AbnormalSignal,
) -> tuple[DiagnosisReport, list[dict[str, Any]]]:
    """
    Runs a 2-agent strictly Read-Only Root Cause Analysis workflow for a detected AbnormalSignal.
    Returns (DiagnosisReport, audit_log_entries).
    """
    clear_audit_log()
    llm = _build_llm(temperature=0.1)

    if llm is None:
        return (
            DiagnosisReport(
                signal_id=signal.signal_id,
                what_went_wrong="GEMINI_API_KEY is not configured.",
                where="Environment configuration (.env)",
                why="Cannot execute RCA agents without GEMINI_API_KEY.",
                confidence_score=0.0,
                confidence_level="Low",
                confidence_rationale="Agent execution skipped due to missing API key.",
                supporting_evidence=[],
                ruled_out_hypotheses=[],
                read_only_verified=True,
                tool_calls_executed=0,
            ),
            [],
        )

    investigator = Agent(
        role="Read-Only Data Platform Investigator",
        goal=(
            "Trace an abnormal live data platform signal upstream across lineage, read-only SQL tables, "
            "structured ETL logs, and recent deployments to collect verbatim corroborating evidence."
        ),
        backstory=(
            "You are a senior Data Reliability Engineer specializing in zero-mutation Root Cause Analysis. "
            "You never assume the symptom table is the root cause; you always inspect lineage, compare raw, "
            "staging, and mart tables with SELECT queries, search WARN/ERROR logs for the affected batch, "
            "and check recent deployments."
        ),
        tools=READONLY_TOOLS,
        llm=llm,
        verbose=True,
        allow_delegation=False,
        max_iter=7,
    )

    diagnostician = Agent(
        role="Evidence-Backed Root Cause Diagnostician",
        goal=(
            "Synthesize the investigator's verbatim tool outputs into a strict JSON DiagnosisReport stating "
            "WHAT went wrong, WHERE it originated, WHY it happened, ruled-out hypotheses, and exact evidence."
        ),
        backstory=(
            "You are a forensic incident commander. Every claim must be backed by verbatim SQL rows, "
            "log lines, lineage nodes, or deployment diffs collected during investigation. Never invent data."
        ),
        llm=llm,
        verbose=True,
        allow_delegation=False,
        max_iter=3,
    )

    prev_batch = max(1, signal.batch_id - 1)

    investigate_task = Task(
        description=(
            f"An abnormal signal fired on our live payment data platform:\n"
            f"{signal.model_dump_json(indent=2)}\n\n"
            "Execute a systematic READ-ONLY investigation using your tools:\n"
            "1. Call `get_lineage` to inspect upstream dependencies of `mart_merchant_summary`.\n"
            "2. Call `query_db_readonly` to inspect `pipeline_runs`, `raw_payments`, `stg_payments`, and "
            f"`mart_merchant_summary` for batch_id={signal.batch_id} vs healthy baseline batch_id={prev_batch}.\n"
            "3. Call `search_logs_readonly` for WARN/ERROR entries or logs matching this batch_id.\n"
            "4. Call `get_recent_deployments` to check if a recent config, schema, or code deployment triggered the failure.\n\n"
            "Return a structured investigation dossier containing exact tool calls and verbatim excerpts from every source checked."
        ),
        expected_output=(
            "A complete evidence dossier listing exact read-only queries/filters executed and verbatim excerpts "
            "from lineage, database tables, ETL logs, and recent deployments."
        ),
        agent=investigator,
    )

    diagnose_task = Task(
        description=(
            f"Using ONLY the investigator's evidence dossier for signal_id='{signal.signal_id}', produce a final Root Cause Diagnosis.\n"
            "Return ONLY a valid JSON object matching this exact schema (no markdown commentary outside the JSON):\n"
            "{\n"
            f'  "signal_id": "{signal.signal_id}",\n'
            '  "what_went_wrong": "concise summary of the failure",\n'
            '  "where": "exact upstream service, job, or table where the root cause originated",\n'
            '  "why": "step-by-step causal chain from root cause -> intermediate propagation -> downstream symptom",\n'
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
            '  "ruled_out_hypotheses": ["at least 2 plausible alternative causes ruled out by the evidence"]\n'
            "}\n\n"
            "Allowed values for `source` are strictly: \"database\", \"logs\", \"lineage\", \"deployments\".\n"
            "Include at least 3 evidence items across distinct sources when available."
        ),
        expected_output="A single valid JSON object conforming to the DiagnosisReport schema.",
        agent=diagnostician,
        context=[investigate_task],
    )

    crew = Crew(
        agents=[investigator, diagnostician],
        tasks=[investigate_task, diagnose_task],
        process=Process.sequential,
        verbose=True,
    )

    crew_result = crew.kickoff()
    raw_output = str(getattr(crew_result, "raw", crew_result))
    audit_entries = get_audit_log()

    try:
        parsed = _extract_json_block(raw_output)
        normalized = _normalize_report_payload(parsed, signal.signal_id)
        report = DiagnosisReport.model_validate(normalized)
    except Exception as exc:
        report = DiagnosisReport(
            signal_id=signal.signal_id,
            what_went_wrong=signal.summary,
            where="See raw investigation output",
            why=raw_output[:1200],
            confidence_score=0.5,
            confidence_level="Low",
            confidence_rationale=f"Fallback parse used ({exc}).",
            supporting_evidence=[
                EvidenceItem(
                    source="database",
                    timestamp=signal.detected_at,
                    tool_call="auto-audit",
                    raw_excerpt=f"Executed {len(audit_entries)} read-only tool calls.",
                )
            ],
            ruled_out_hypotheses=[
                "JSON schema parsing fallback triggered; inspect raw investigation trace."
            ],
        )

    report = _calibrate_confidence(report, audit_entries)
    return report, audit_entries