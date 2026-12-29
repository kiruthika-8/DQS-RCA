from __future__ import annotations

import html
import json
import time

import altair as alt
import pandas as pd
import streamlit as st

from agents.crew_agents import run_rca_and_approval_package
from core.detector import observe_platform
from core.platform_sim import (
    DEPLOYMENTS_PATH,
    LINEAGE_PATH,
    init_platform,
    run_next_batch,
)
from core.readonly_tools import (
    get_approval_decisions,
    get_audit_log,
    record_approval_decision,
    run_write_block_self_test,
)
from core.schemas import ApprovalPackage


st.set_page_config(
    page_title="DQS-RCA | Read-Only Data Platform RCA & Approval Gate",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)


# ---------------------------------------------------------------------------
# Design System CSS (Dark Incident Command Center Theme)
# ---------------------------------------------------------------------------

def inject_custom_css() -> None:
    st.markdown(
        """
        <style>
        .stApp {
            background: radial-gradient(circle at 12% 0%, #13203d 0%, #090e1a 48%, #070b14 100%);
            color: #e2e8f0;
        }
        .block-container {
            padding-top: 1.5rem;
            padding-bottom: 3rem;
            max-width: 1320px;
        }
        [data-testid="stSidebar"] {
            background-color: #0b1222;
            border-right: 1px solid #1e293b;
        }

        /* Hero Header */
        .hero-shell {
            padding: 1.35rem 1.65rem;
            border-radius: 16px;
            border: 1px solid rgba(56, 189, 248, 0.22);
            background: linear-gradient(135deg, rgba(15, 29, 58, 0.92) 0%, rgba(11, 18, 34, 0.95) 100%);
            box-shadow: 0 14px 34px rgba(0, 0, 0, 0.32);
            margin-bottom: 1.15rem;
        }
        .hero-row {
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 0.75rem;
        }
        .hero-title {
            font-size: 1.68rem;
            font-weight: 800;
            color: #f8fafc;
            letter-spacing: -0.02em;
            margin: 0;
        }
        .hero-sub {
            font-size: 0.92rem;
            color: #94a3b8;
            margin-top: 0.28rem;
        }

        /* Pills */
        .pill {
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            padding: 0.24rem 0.72rem;
            border-radius: 999px;
            font-size: 0.74rem;
            font-weight: 700;
            letter-spacing: 0.03em;
            white-space: nowrap;
        }
        .pill-green {
            background: rgba(16, 185, 129, 0.14);
            color: #34d399;
            border: 1px solid rgba(52, 211, 153, 0.42);
        }
        .pill-blue {
            background: rgba(56, 189, 248, 0.14);
            color: #38bdf8;
            border: 1px solid rgba(56, 189, 248, 0.42);
        }
        .pill-amber {
            background: rgba(245, 158, 11, 0.15);
            color: #fbbf24;
            border: 1px solid rgba(251, 191, 36, 0.45);
        }
        .pill-red {
            background: rgba(239, 68, 68, 0.16);
            color: #f87171;
            border: 1px solid rgba(248, 113, 113, 0.45);
        }
        .pill-purple {
            background: rgba(168, 85, 247, 0.15);
            color: #c084fc;
            border: 1px solid rgba(192, 132, 252, 0.42);
        }

        /* 4-Stage Workflow Stepper */
        .stepper-grid {
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            gap: 0.65rem;
            margin-bottom: 1.2rem;
        }
        .step-box {
            padding: 0.72rem 0.9rem;
            border-radius: 11px;
            border: 1px solid #1e293b;
            background: rgba(15, 23, 42, 0.72);
        }
        .step-done {
            border-color: rgba(16, 185, 129, 0.48);
            background: rgba(16, 185, 129, 0.09);
        }
        .step-alert {
            border-color: rgba(239, 68, 68, 0.55);
            background: rgba(239, 68, 68, 0.10);
        }
        .step-gate {
            border-color: rgba(245, 158, 11, 0.58);
            background: rgba(245, 158, 11, 0.10);
        }
        .step-kicker {
            font-size: 0.7rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.07em;
            color: #94a3b8;
        }
        .step-name {
            font-size: 0.92rem;
            font-weight: 700;
            color: #f8fafc;
            margin-top: 0.14rem;
        }
        .step-state {
            font-size: 0.75rem;
            color: #cbd5e1;
            margin-top: 0.18rem;
        }

        /* KPI & Surface Cards */
        .kpi-card {
            padding: 1.02rem 1.18rem;
            border-radius: 12px;
            border: 1px solid #1e293b;
            background: rgba(15, 23, 42, 0.82);
            height: 100%;
        }
        .kpi-breach {
            border-color: rgba(239, 68, 68, 0.55);
            background: linear-gradient(180deg, rgba(127, 29, 29, 0.22) 0%, rgba(15, 23, 42, 0.92) 100%);
        }
        .kpi-label {
            font-size: 0.72rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.07em;
            color: #94a3b8;
            margin-bottom: 0.28rem;
        }
        .kpi-val {
            font-size: 1.62rem;
            font-weight: 800;
            color: #f8fafc;
            line-height: 1.15;
        }
        .kpi-sub {
            font-size: 0.79rem;
            color: #94a3b8;
            margin-top: 0.30rem;
        }

        /* Diagnosis & Remediation Cards */
        .surface-card {
            padding: 1.08rem 1.25rem;
            border-radius: 12px;
            border: 1px solid #22304a;
            background: rgba(15, 23, 42, 0.84);
            margin-bottom: 0.8rem;
            height: 100%;
        }
        .accent-left-cyan { border-left: 4px solid #38bdf8; }
        .accent-left-amber { border-left: 4px solid #f59e0b; }
        .accent-left-green { border-left: 4px solid #10b981; }
        .accent-left-red { border-left: 4px solid #ef4444; }
        .accent-left-purple { border-left: 4px solid #a855f7; }

        .signal-box {
            padding: 1.12rem 1.35rem;
            border-radius: 12px;
            border: 1px solid rgba(239, 68, 68, 0.55);
            background: linear-gradient(135deg, rgba(127, 29, 29, 0.28) 0%, rgba(15, 23, 42, 0.88) 100%);
            margin-bottom: 0.95rem;
        }
        .gate-box {
            padding: 1.22rem 1.4rem;
            border-radius: 14px;
            border: 1.5px solid rgba(245, 158, 11, 0.62);
            background: linear-gradient(135deg, rgba(120, 53, 15, 0.24) 0%, rgba(15, 23, 42, 0.92) 100%);
            margin-bottom: 1rem;
        }
        .gate-box-approved {
            border-color: rgba(16, 185, 129, 0.62);
            background: linear-gradient(135deg, rgba(6, 78, 59, 0.26) 0%, rgba(15, 23, 42, 0.92) 100%);
        }
        .section-title {
            font-size: 1.18rem;
            font-weight: 800;
            color: #f8fafc;
            margin: 0.3rem 0 0.65rem 0;
        }
        .card-body {
            font-size: 0.93rem;
            color: #e2e8f0;
            line-height: 1.55;
        }
        .risk-card {
            padding: 0.92rem 1.08rem;
            border-radius: 10px;
            border: 1px solid #25334d;
            background: rgba(15, 23, 42, 0.88);
            margin-bottom: 0.68rem;
        }
        @media (max-width: 900px) {
            .stepper-grid { grid-template-columns: repeat(2, 1fr); }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_kpi(label: str, value: str, subtext: str, breach: bool = False) -> None:
    cls = "kpi-card kpi-breach" if breach else "kpi-card"
    st.markdown(
        f"""
        <div class="{cls}">
            <div class="kpi-label">{html.escape(label)}</div>
            <div class="kpi-val">{html.escape(value)}</div>
            <div class="kpi-sub">{html.escape(subtext)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_stepper(has_signal: bool, pkg: ApprovalPackage | None) -> None:
    if pkg is not None:
        s1_cls, s1_st = "step-box step-done", "✓ Anomaly captured"
        s2_cls, s2_st = (
            "step-box step-done",
            f"✓ {pkg.diagnosis.confidence_level} ({int(pkg.diagnosis.confidence_score * 100)}%)",
        )
        if pkg.dry_run is not None:
            dry_tag = "Shadow dry-run PASSED" if pkg.dry_run.overall_passed else "Shadow dry-run FAILED"
            s3_cls = "step-box step-done" if pkg.dry_run.overall_passed else "step-box step-alert"
            s3_st = f"✓ Plan ready • {dry_tag}"
        else:
            s3_cls, s3_st = "step-box step-done", "✓ Risks, impact & rollback ready"

        if pkg.status == "AWAITING_HUMAN_APPROVAL":
            s4_cls, s4_st = "step-box step-gate", "🛑 Halted — awaiting human"
        elif pkg.status == "APPROVED_FOR_MANUAL_EXECUTION":
            s4_cls, s4_st = "step-box step-done", "✓ Approved (manual execution)"
        else:
            s4_cls, s4_st = "step-box step-alert", f"• {pkg.status.replace('_', ' ').title()}"
    elif has_signal:
        s1_cls, s1_st = "step-box step-alert", "▲ Active incident signal"
        s2_cls, s2_st = "step-box", "Pending investigation"
        s3_cls, s3_st = "step-box", "Pending diagnosis & dry-run"
        s4_cls, s4_st = "step-box", "Gate armed (no write tools)"
    else:
        s1_cls, s1_st = "step-box step-done", "● Watching rolling baseline"
        s2_cls, s2_st = "step-box", "Standby"
        s3_cls, s3_st = "step-box", "Standby"
        s4_cls, s4_st = "step-box", "Gate armed (no write tools)"

    st.markdown(
        f"""
        <div class="stepper-grid">
            <div class="{s1_cls}">
                <div class="step-kicker">Stage 01</div>
                <div class="step-name">Observe & Detect</div>
                <div class="step-state">{html.escape(s1_st)}</div>
            </div>
            <div class="{s2_cls}">
                <div class="step-kicker">Stage 02</div>
                <div class="step-name">Read-Only Diagnosis</div>
                <div class="step-state">{html.escape(s2_st)}</div>
            </div>
            <div class="{s3_cls}">
                <div class="step-kicker">Stage 03</div>
                <div class="step-name">Remediation & Dry-Run</div>
                <div class="step-state">{html.escape(s3_st)}</div>
            </div>
            <div class="{s4_cls}">
                <div class="step-kicker">Stage 04</div>
                <div class="step-name">Human Approval Gate</div>
                <div class="step-state">{html.escape(s4_st)}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def severity_pill_html(severity: str) -> str:
    s = severity.strip().capitalize()
    cls = {"High": "pill-red", "Medium": "pill-amber", "Low": "pill-green"}.get(s, "pill-blue")
    return f'<span class="pill {cls}">{html.escape(s.upper())}</span>'


def build_approval_markdown(pkg: ApprovalPackage) -> str:
    sig = pkg.signal
    d = pkg.diagnosis
    r = pkg.remediation
    lines = [
        f"# DQS-RCA Change Approval Package — `{pkg.package_id}`",
        f"_Created: {pkg.created_at} | Status: **{pkg.status}**_",
        f"_Changes Applied by Agent: **`{pkg.changes_applied}`** | Stopped at Human Gate: **`{pkg.stopped_at_human_gate}`**_",
        "",
        "## 1. Abnormal Signal",
        f"- **Signal ID:** `{sig.signal_id}` ({sig.severity.upper()})",
        f"- **Table / Batch:** `{sig.table_name}` (Batch #{sig.batch_id})",
        f"- **Metric:** `{sig.metric_name}` — Observed `{sig.observed_value}` (Expected `{sig.expected_range}`)",
        "",
        "## 2. Root Cause Diagnosis",
        f"- **Confidence:** {d.confidence_level} ({d.confidence_score:.2f}) — {d.confidence_rationale}",
        f"- **What Went Wrong:** {d.what_went_wrong}",
        f"- **Where:** {d.where}",
        f"- **Why:** {d.why}",
        "",
        "### Supporting Read-Only Evidence",
    ]
    for i, ev in enumerate(d.supporting_evidence, 1):
        lines.extend(
            [
                f"- **Evidence #{i} [{ev.source.upper()}]** (`{ev.timestamp}`) — `{ev.tool_call}`",
                f"  ```text\n  {ev.raw_excerpt}\n  ```",
            ]
        )
    if d.ruled_out_hypotheses:
        lines.append("\n### Ruled-Out Hypotheses")
        for h in d.ruled_out_hypotheses:
            lines.append(f"- {h}")

    lines.extend(
        [
            "",
            "## 3. Remediation Recommendation (PROPOSAL ONLY — NOT APPLIED)",
            f"- **Target Component:** `{r.target_component}`",
            f"- **Summary:** {r.summary}",
            "",
            "### Proposed Human-Executable Steps",
            *[f"{i}. {s}" for i, s in enumerate(r.proposed_steps, 1)],
            "",
            "### Proposed Patch Preview",
            "```diff",
            r.proposed_patch_preview,
            "```",
            "",
            "### Risks & Mitigations",
            "| Severity | Risk | Mitigation |",
            "| :--- | :--- | :--- |",
            *[f"| {rk.severity} | {rk.risk} | {rk.mitigation} |" for rk in r.risks],
            "",
            "### Impact Assessment",
            f"- **Affected Systems:** {', '.join(r.impact.affected_systems)}",
            f"- **Estimated Downtime:** {r.impact.estimated_downtime}",
            f"- **Data Backfill Scope:** {r.impact.data_backfill_scope}",
            f"- **Business Impact:** {r.impact.business_impact}",
            "",
            "### Validation Approach",
            "- **Pre-Change Checks:**",
            *[f"  - {c}" for c in r.validation_approach.pre_change_checks],
            "- **Post-Change Checks:**",
            *[f"  - {c}" for c in r.validation_approach.post_change_checks],
            f"- **Success Criteria:** {r.validation_approach.success_criteria}",
            "",
            "### Rollback Considerations",
            "- **Rollback Triggers:**",
            *[f"  - {t}" for t in r.rollback_considerations.rollback_triggers],
            "- **Rollback Steps:**",
            *[f"{i}. {s}" for i, s in enumerate(r.rollback_considerations.rollback_steps, 1)],
            f"- **Data Recovery Notes:** {r.rollback_considerations.data_recovery_notes}",
            f"- **Estimated Rollback Time:** {r.rollback_considerations.estimated_rollback_time}",
        ]
    )

    if pkg.dry_run is not None:
        dr = pkg.dry_run
        lines.extend(
            [
                "",
                "### Shadow Snapshot Dry-Run Verification (Ephemeral Clone Only)",
                f"- **Sandbox Mode:** `{dr.sandbox_mode}`",
                f"- **Result:** {'PASSED' if dr.overall_passed else 'FAILED'} — {dr.fault_class}",
                f"- **Live DB Unchanged (SHA-256):** `{dr.live_db_unchanged}` | **Ephemeral Clone Destroyed:** `{dr.sandbox_cleaned_up}`",
                "",
                "| Metric | Live (Before) | Shadow (After) | Delta |",
                "| :--- | :---: | :---: | :---: |",
                *[f"| {m.metric} | {m.before_value} | {m.after_value} | {m.delta} |" for m in dr.metric_deltas],
                "",
                "| Validation Assertion | Expected | Observed | Result |",
                "| :--- | :--- | :--- | :---: |",
                *[
                    f"| {chk.check_name} | {chk.expected} | {chk.observed} | {'PASS' if chk.passed else 'FAIL'} |"
                    for chk in dr.validation_checks
                ],
            ]
        )

    lines.extend(
        [
            "",
            "## 4. Cryptographic Integrity Proof",
            "| Investigated Surface | SHA-256 Before | SHA-256 After | Unchanged |",
            "| :--- | :--- | :--- | :---: |",
            *[
                f"| `{ic.surface}` | `{ic.sha256_before[:16]}...` | `{ic.sha256_after[:16]}...` | {'YES' if ic.unchanged else 'NO'} |"
                for ic in pkg.integrity_checks
            ],
        ]
    )

    if pkg.reviewer_name:
        lines.extend(
            [
                "",
                "## 5. Human Approval Gate Decision",
                f"- **Decision:** `{pkg.status}`",
                f"- **Reviewer:** {pkg.reviewer_name} ({pkg.reviewer_role})",
                f"- **Decided At:** {pkg.decided_at}",
                f"- **Notes:** {pkg.reviewer_notes or 'None'}",
            ]
        )
    return "\n".join(lines)


def reset_workflow_state() -> None:
    st.session_state["approval_package"] = None
    st.session_state["rca_audit"] = []
    st.session_state["run_duration_sec"] = 0.0
    st.session_state["decision_flash"] = None


# Session defaults
for _k, _v in {
    "approval_package": None,
    "rca_audit": [],
    "run_duration_sec": 0.0,
    "write_test_result": None,
    "decision_flash": None,
}.items():
    if _k not in st.session_state:
        st.session_state[_k] = _v

inject_custom_css()
init_platform(reset=False)


# ---------------------------------------------------------------------------
# Sidebar Controls
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("## 🛡️ DQS-RCA")
    st.caption("Read-Only RCA, Shadow Dry-Run & Human Gate")
    st.markdown("---")

    page = st.radio(
        "Navigation",
        ["Command Center", "Architecture & Rubric"],
        label_visibility="collapsed",
    )

    st.markdown("---")
    st.markdown("##### Pipeline Controls")
    col_r1, col_r2 = st.columns(2)
    with col_r1:
        if st.button("🔄 Reset", use_container_width=True, help="Reset to 5 healthy baseline batches"):
            init_platform(reset=True)
            reset_workflow_state()
            st.rerun()
    with col_r2:
        if st.button("▶️ +Batch", use_container_width=True, help="Ingest next healthy batch"):
            run_next_batch("healthy")
            reset_workflow_state()
            st.rerun()

    st.markdown("---")
    st.markdown("##### ⚡ Chaos Fault Injector")
    st.caption("Simulate a realistic live multi-system incident.")

    if st.button("🧬 Schema Drift (Null Spike)", type="primary", use_container_width=True):
        run_next_batch("schema_drift_nulls")
        reset_workflow_state()
        st.rerun()

    if st.button("🌪️ Duplicate Storm", type="primary", use_container_width=True):
        run_next_batch("duplicate_storm")
        reset_workflow_state()
        st.rerun()

    if st.button("💥 ETL Crash (Stale Mart)", type="primary", use_container_width=True):
        run_next_batch("etl_crash_stale")
        reset_workflow_state()
        st.rerun()

    st.markdown("---")
    st.markdown("##### 🔒 Read-Only Self-Test")
    st.caption("Attempts `DELETE` against SQL Guard and SQLite `?mode=ro`.")

    if st.button("🛡️ Test Write-Block Guard", use_container_width=True):
        st.session_state["write_test_result"] = run_write_block_self_test()

    wt = st.session_state.get("write_test_result")
    if wt:
        if wt["layer1_sql_guard_blocked"] and wt["layer2_db_engine_blocked"] and wt["db_unchanged"]:
            st.success("Blocked at both layers • DB hash unchanged")
        else:
            st.error("Guard self-test reported an issue")
        with st.expander("View Proof Details", expanded=True):
            st.code(wt["attempted_sql"], language="sql")
            st.caption(f"**Layer 1 (SQL Guard):** {wt['layer1_message']}")
            st.caption(f"**Layer 2 (SQLite `mode=ro`):** {wt['layer2_message']}")
            st.caption(f"**SHA-256:** `{wt['db_sha256_before'][:14]}...` == `{wt['db_sha256_after'][:14]}...`")


# ---------------------------------------------------------------------------
# PAGE 1: Incident Command Center (Full Level 02 + Shadow Dry-Run Workflow)
# ---------------------------------------------------------------------------
if page == "Command Center":
    signals, metrics_df, summary = observe_platform()
    pdf = pd.DataFrame(metrics_df.to_dicts()) if metrics_df.height > 0 else pd.DataFrame()
    pkg: ApprovalPackage | None = st.session_state.get("approval_package")

    is_healthy = summary["status"] == "HEALTHY"
    health_pill = (
        '<span class="pill pill-blue">● PLATFORM HEALTHY</span>'
        if is_healthy
        else f'<span class="pill pill-red">▲ {len(signals)} ANOMALY SIGNAL(S)</span>'
    )
    gate_pill = (
        '<span class="pill pill-amber">🛑 HUMAN GATE ARMED</span>'
        if pkg is None or pkg.status == "AWAITING_HUMAN_APPROVAL"
        else f'<span class="pill pill-green">✓ {html.escape(pkg.status.replace("_", " "))}</span>'
    )

    st.markdown(
        f"""
        <div class="hero-shell">
            <div class="hero-row">
                <div>
                    <div class="hero-title">🛡️ DQS-RCA Incident Command Center</div>
                    <div class="hero-sub">
                        Live Detection → Read-Only Diagnosis → Remediation & Shadow Dry-Run → Human Approval Gate
                    </div>
                </div>
                <div style="display:flex; gap:0.45rem; flex-wrap:wrap; align-items:center;">
                    <span class="pill pill-green">🔒 STRICT READ-ONLY</span>
                    {health_pill}
                    {gate_pill}
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    render_stepper(has_signal=bool(signals), pkg=pkg)

    # Top Telemetry KPI Strip
    lag = int(summary["mart_lag_sec"])
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi("Latest Batch", f"Batch #{summary['latest_batch']}", f"Mart rows: {summary['latest_mart_txns']:,}")
    with k2:
        null_pct = float(summary["latest_null_pct"])
        render_kpi(
            "Null Amount Rate",
            f"{null_pct:.1f}%",
            "Threshold ≤ 5.0%" if null_pct <= 5.0 else "BREACHED (>5.0%)",
            breach=(null_pct >= 5.0),
        )
    with k3:
        dup_pct = float(summary["latest_dup_pct"])
        render_kpi(
            "Duplicate Txn Rate",
            f"{dup_pct:.1f}%",
            "Threshold ≤ 5.0%" if dup_pct <= 5.0 else "BREACHED (>5.0%)",
            breach=(dup_pct >= 5.0),
        )
    with k4:
        render_kpi(
            "Mart Freshness Lag",
            f"{lag}s",
            "SLA ≤ 300s" if lag <= 300 else "SLA BREACHED (>300s)",
            breach=(lag > 300),
        )

    st.markdown("")

    # Live Telemetry Charts (Altair dark transparent)
    if not pdf.empty:
        c1, c2 = st.columns(2, gap="medium")
        with c1:
            vol_chart = (
                alt.Chart(pdf)
                .mark_area(
                    line={"color": "#38bdf8", "strokeWidth": 2.4},
                    color="rgba(56, 189, 248, 0.16)",
                    point={"color": "#38bdf8", "size": 65},
                )
                .encode(
                    x=alt.X("batch_id:O", title="Batch ID"),
                    y=alt.Y("mart_txn_count:Q", title="Downstream Mart Rows"),
                    tooltip=["batch_id", "raw_row_count", "mart_txn_count", "mart_total_amount"],
                )
                .properties(title="Downstream Mart Volume by Batch", height=225, background="transparent")
                .configure_view(strokeWidth=0)
                .configure_axis(labelColor="#94a3b8", titleColor="#cbd5e1", gridColor="#1e293b", domainColor="#334155")
                .configure_title(color="#f1f5f9", fontSize=13, anchor="start")
            )
            st.altair_chart(vol_chart, use_container_width=True)

        with c2:
            rate_df = pdf.melt(
                id_vars=["batch_id"],
                value_vars=["null_amount_pct", "duplicate_pct"],
                var_name="Metric",
                value_name="Percent",
            )
            line_layer = (
                alt.Chart(rate_df)
                .mark_line(point={"size": 65}, strokeWidth=2.5)
                .encode(
                    x=alt.X("batch_id:O", title="Batch ID"),
                    y=alt.Y("Percent:Q", title="Anomaly Rate (%)"),
                    color=alt.Color(
                        "Metric:N",
                        scale=alt.Scale(
                            domain=["null_amount_pct", "duplicate_pct"],
                            range=["#f87171", "#fbbf24"],
                        ),
                        legend=alt.Legend(title=None, orient="top", labelColor="#cbd5e1"),
                    ),
                    tooltip=["batch_id", "Metric", "Percent"],
                )
            )
            threshold_rule = (
                alt.Chart(pd.DataFrame({"y": [5.0]}))
                .mark_rule(color="#64748b", strokeDash=[5, 4], strokeWidth=1.4)
                .encode(y="y:Q")
            )
            drift_chart = (
                (line_layer + threshold_rule)
                .properties(title="Quality Drift Signals vs. 5% Alert Threshold", height=225, background="transparent")
                .configure_view(strokeWidth=0)
                .configure_axis(labelColor="#94a3b8", titleColor="#cbd5e1", gridColor="#1e293b", domainColor="#334155")
                .configure_title(color="#f1f5f9", fontSize=13, anchor="start")
            )
            st.altair_chart(drift_chart, use_container_width=True)

    st.markdown("---")
    st.markdown('<div class="section-title">01 · Observe & Detect — Active Abnormal Signal</div>', unsafe_allow_html=True)

    if not signals:
        st.info(
            "All monitored signals on `mart_merchant_summary` are within rolling baselines. "
            "Trigger a live fault using the **⚡ Chaos Fault Injector** in the sidebar to start the full Detect → Diagnose → Remediate & Shadow Dry-Run → Approval Gate workflow."
        )
    else:
        selected_idx = 0
        if len(signals) > 1:
            selected_idx = st.selectbox(
                "Select Abnormal Signal",
                options=list(range(len(signals))),
                format_func=lambda i: f"{signals[i].signal_id} — {signals[i].metric_name} on {signals[i].table_name}",
            )
        active_signal = signals[selected_idx]

        st.markdown(
            f"""
            <div class="signal-box">
                <div class="hero-row">
                    <strong style="color:#fca5a5; font-size:1.02rem;">🚨 {html.escape(active_signal.signal_id)} · {html.escape(active_signal.severity.upper())}</strong>
                    <span style="font-size:0.8rem; color:#cbd5e1;">Detected {html.escape(active_signal.detected_at)}</span>
                </div>
                <div style="margin-top:0.45rem; font-size:0.94rem; color:#f8fafc;">{html.escape(active_signal.summary)}</div>
                <div style="margin-top:0.55rem; font-size:0.82rem; color:#cbd5e1;">
                    <strong>Table:</strong> <code>{html.escape(active_signal.table_name)}</code> &nbsp;|&nbsp;
                    <strong>Metric:</strong> <code>{html.escape(active_signal.metric_name)}</code> &nbsp;|&nbsp;
                    <strong>Expected:</strong> <code>{html.escape(active_signal.expected_range)}</code> &nbsp;|&nbsp;
                    <strong>Observed:</strong> <code>{html.escape(active_signal.observed_value)}</code>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if st.button(
            "🔎 Run Read-Only RCA, Shadow Dry-Run & Build Approval Package",
            type="primary",
            use_container_width=True,
        ):
            with st.status("Executing 3-agent read-only workflow + ephemeral shadow dry-run...", expanded=True) as status_box:
                st.write("1. Capturing pre-run SHA-256 hashes across SQLite, lineage, logs & deployments...")
                st.write("2. Running **Investigator** (4 read-only tools) → **Diagnostician** → **Remediation Architect** (0 tools)...")
                st.write("3. Cloning live DB (`?mode=ro`) into an ephemeral Shadow Sandbox to verify the proposed fix...")
                t0 = time.perf_counter()
                package, audit_entries = run_rca_and_approval_package(active_signal)
                elapsed = round(time.perf_counter() - t0, 2)
                st.write("4. Destroying shadow clone, verifying post-run SHA-256 hashes & halting at Human Approval Gate...")
                st.session_state["approval_package"] = package
                st.session_state["rca_audit"] = audit_entries
                st.session_state["run_duration_sec"] = elapsed
                st.session_state["decision_flash"] = None
                status_box.update(
                    label=f"Approval Package {package.package_id} ready in {elapsed}s — HALTED at Human Gate (0 live changes applied)",
                    state="complete",
                    expanded=False,
                )
            st.rerun()

    # -----------------------------------------------------------------------
    # Stage 2, 3 & 4 Renderers
    # -----------------------------------------------------------------------
    pkg = st.session_state.get("approval_package")
    if pkg is not None:
        d = pkg.diagnosis
        r = pkg.remediation

        # --- STAGE 2: Root Cause Diagnosis ---
        st.markdown("---")
        st.markdown('<div class="section-title">02 · Root Cause Diagnosis & Supporting Evidence</div>', unsafe_allow_html=True)

        conf_color = {"High": "#34d399", "Medium": "#fbbf24", "Low": "#f87171"}.get(d.confidence_level, "#38bdf8")
        conf_pill = {"High": "pill-green", "Medium": "pill-amber", "Low": "pill-red"}.get(d.confidence_level, "pill-blue")

        dl, dr = st.columns([1.05, 1.95], gap="large")
        with dl:
            source_chips = " ".join(
                f'<span class="pill pill-blue">{html.escape(src.upper())}</span>'
                for src in d.verified_sources
            ) or '<span class="pill pill-amber">NONE VERIFIED</span>'

            st.markdown(
                f"""
                <div class="surface-card">
                    <div class="kpi-label">Calibrated Confidence</div>
                    <div style="font-size:2.9rem; font-weight:800; color:{conf_color}; line-height:1.05; margin:0.2rem 0 0.5rem 0;">
                        {int(d.confidence_score * 100)}<span style="font-size:1.3rem; opacity:0.65;">%</span>
                    </div>
                    <span class="pill {conf_pill}">{html.escape(d.confidence_level)} Confidence</span>
                    <div style="margin-top:0.85rem;">
                        <div class="kpi-label">Audit-Verified Sources</div>
                        <div style="display:flex; flex-wrap:wrap; gap:0.35rem; margin-top:0.25rem;">{source_chips}</div>
                    </div>
                    <div style="margin-top:0.9rem; font-size:0.83rem; color:#94a3b8; line-height:1.5;">
                        <strong>Tool Calls:</strong> {pkg.read_only_audit_count} read-only &nbsp;•&nbsp;
                        <strong>Duration:</strong> {st.session_state['run_duration_sec']}s
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            st.progress(min(max(d.confidence_score, 0.0), 1.0))
            st.caption(d.confidence_rationale)

        with dr:
            st.markdown(
                f"""
                <div class="surface-card accent-left-cyan">
                    <div class="kpi-label">What Went Wrong</div>
                    <div class="card-body">{html.escape(d.what_went_wrong)}</div>
                </div>
                <div class="surface-card accent-left-amber">
                    <div class="kpi-label">Where (Originating Component)</div>
                    <div class="card-body">{html.escape(d.where)}</div>
                </div>
                <div class="surface-card accent-left-green">
                    <div class="kpi-label">Why (End-to-End Causal Chain)</div>
                    <div class="card-body">{html.escape(d.why)}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        ev_col, ro_col = st.columns([1.6, 1.0], gap="large")
        with ev_col:
            st.markdown("**Supporting Read-Only Evidence**")
            for idx, ev in enumerate(d.supporting_evidence, 1):
                with st.expander(f"#{idx} [{ev.source.upper()}] {ev.tool_call[:78]}", expanded=(idx == 1)):
                    st.caption(f"Source: `{ev.source}`  |  Timestamp: `{ev.timestamp}`")
                    st.code(ev.tool_call, language="sql" if ev.source == "database" else "text")
                    st.code(ev.raw_excerpt, language="json")
        with ro_col:
            st.markdown("**Ruled-Out Hypotheses**")
            if d.ruled_out_hypotheses:
                for hyp in d.ruled_out_hypotheses:
                    st.markdown(
                        f'<div class="risk-card" style="font-size:0.87rem; color:#cbd5e1;">🚫 {html.escape(hyp)}</div>',
                        unsafe_allow_html=True,
                    )
            else:
                st.caption("No alternative hypotheses recorded.")

        # --- STAGE 3: Remediation Recommendation + Shadow Sandbox Dry-Run ---
        st.markdown("---")
        fallback_note = (
            '<span class="pill pill-amber">STRUCTURED TEMPLATE FALLBACK</span>'
            if r.fallback_template_used
            else ""
        )
        dryrun_badge = ""
        if pkg.dry_run is not None:
            dryrun_badge = (
                '<span class="pill pill-green">🧪 SHADOW DRY-RUN PASSED</span>'
                if pkg.dry_run.overall_passed
                else '<span class="pill pill-red">🧪 SHADOW DRY-RUN FAILED</span>'
            )

        st.markdown(
            f"""
            <div class="hero-row" style="margin-bottom:0.6rem;">
                <div class="section-title" style="margin:0;">03 · Remediation Recommendation & Shadow Dry-Run</div>
                <div style="display:flex; gap:0.4rem; align-items:center; flex-wrap:wrap;">
                    <span class="pill pill-purple">PROPOSAL ONLY — NOT APPLIED</span>
                    {dryrun_badge}
                    {fallback_note}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown(
            f"""
            <div class="surface-card accent-left-purple">
                <div class="kpi-label">Target Component: {html.escape(r.target_component)}</div>
                <div class="card-body">{html.escape(r.summary)}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        tab_fix, tab_dryrun, tab_risk, tab_val, tab_rb = st.tabs(
            [
                "🛠️ Proposed Fix & Patch Preview",
                "🧪 Shadow Sandbox Dry-Run",
                "⚠️ Risks & Impact",
                "✅ Validation Approach",
                "↩️ Rollback Considerations",
            ]
        )

        with tab_fix:
            st.markdown("**Ordered Human-Executable Steps**")
            for i, step in enumerate(r.proposed_steps, 1):
                st.markdown(f"**{i}.** {step}")
            st.markdown("**Proposed Patch / Diff Preview *(Not Executed)***")
            st.code(r.proposed_patch_preview, language="diff")

        with tab_dryrun:
            dr_rep = pkg.dry_run
            if dr_rep is None:
                st.warning("Shadow dry-run report was not generated for this package.")
            else:
                dr_pill = (
                    '<span class="pill pill-green">✓ ALL SHADOW CHECKS PASSED</span>'
                    if dr_rep.overall_passed
                    else '<span class="pill pill-red">✕ SHADOW CHECK FAILED</span>'
                )
                cleanup_pill = (
                    '<span class="pill pill-blue">🧹 EPHEMERAL CLONE DESTROYED</span>'
                    if dr_rep.sandbox_cleaned_up
                    else '<span class="pill pill-amber">! TEMP DIR PENDING</span>'
                )
                accent_cls = "accent-left-green" if dr_rep.overall_passed else "accent-left-red"
                st.markdown(
                    f"""
                    <div class="surface-card {accent_cls}">
                        <div class="hero-row">
                            <div>
                                <div class="kpi-label">Shadow Sandbox Mode: {html.escape(dr_rep.sandbox_mode)}</div>
                                <strong style="color:#f8fafc; font-size:0.98rem;">{html.escape(dr_rep.fault_class)}</strong>
                            </div>
                            <div style="display:flex; gap:0.4rem; flex-wrap:wrap;">
                                {dr_pill}
                                {cleanup_pill}
                            </div>
                        </div>
                        <div style="font-size:0.86rem; color:#cbd5e1; margin-top:0.45rem;">
                            {html.escape(dr_rep.summary)}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

                dc1, dc2 = st.columns([1.05, 1.15], gap="large")
                with dc1:
                    st.markdown("**Empirical Before vs. After (Ephemeral Clone)**")
                    delta_df = pd.DataFrame(
                        [
                            {
                                "Metric": m.metric,
                                "Live (Before)": m.before_value,
                                "Shadow (After)": m.after_value,
                                "Delta": m.delta,
                            }
                            for m in dr_rep.metric_deltas
                        ]
                    )
                    st.dataframe(delta_df, use_container_width=True, hide_index=True)

                with dc2:
                    st.markdown("**Automated Validation Assertions**")
                    for chk in dr_rep.validation_checks:
                        badge = (
                            '<span class="pill pill-green">PASS</span>'
                            if chk.passed
                            else '<span class="pill pill-red">FAIL</span>'
                        )
                        st.markdown(
                            f"""
                            <div class="risk-card" style="padding:0.65rem 0.85rem; margin-bottom:0.45rem;">
                                <div style="display:flex; justify-content:space-between; align-items:center; gap:0.5rem;">
                                    <strong style="font-size:0.86rem; color:#f8fafc;">{html.escape(chk.check_name)}</strong>
                                    {badge}
                                </div>
                                <div style="font-size:0.79rem; color:#94a3b8; margin-top:0.22rem;">
                                    Expected: <code>{html.escape(chk.expected)}</code> &nbsp;|&nbsp;
                                    Observed: <code>{html.escape(chk.observed)}</code>
                                </div>
                            </div>
                            """,
                            unsafe_allow_html=True,
                        )

                with st.expander("🧾 View Exact SQL Replayed Inside Ephemeral Sandbox (Never Run on Live DB)"):
                    st.code("\n\n".join(dr_rep.sql_executed_in_sandbox), language="sql")

        with tab_risk:
            rc1, rc2 = st.columns([1.2, 1.0], gap="large")
            with rc1:
                st.markdown("**Risk Register & Mitigations**")
                for rk in r.risks:
                    st.markdown(
                        f"""
                        <div class="risk-card">
                            <div style="margin-bottom:0.35rem;">{severity_pill_html(rk.severity)} &nbsp;<strong style="color:#f8fafc;">{html.escape(rk.risk)}</strong></div>
                            <div style="font-size:0.86rem; color:#cbd5e1;"><strong>Mitigation:</strong> {html.escape(rk.mitigation)}</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
            with rc2:
                st.markdown("**Impact Assessment**")
                systems = ", ".join(r.impact.affected_systems) or "N/A"
                st.markdown(
                    f"""
                    <div class="surface-card">
                        <div class="kpi-label">Affected Systems</div>
                        <div class="card-body" style="margin-bottom:0.7rem;"><code>{html.escape(systems)}</code></div>
                        <div class="kpi-label">Estimated Downtime</div>
                        <div class="card-body" style="margin-bottom:0.7rem;">{html.escape(r.impact.estimated_downtime)}</div>
                        <div class="kpi-label">Data Backfill Scope</div>
                        <div class="card-body" style="margin-bottom:0.7rem;">{html.escape(r.impact.data_backfill_scope)}</div>
                        <div class="kpi-label">Business Impact</div>
                        <div class="card-body">{html.escape(r.impact.business_impact)}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

        with tab_val:
            vc1, vc2 = st.columns(2, gap="large")
            with vc1:
                st.markdown("**Pre-Change Read-Only Checks**")
                for chk in r.validation_approach.pre_change_checks:
                    st.markdown(f"- `{chk}`" if chk.upper().startswith("SELECT") else f"- {chk}")
            with vc2:
                st.markdown("**Post-Change Verification Checks**")
                for chk in r.validation_approach.post_change_checks:
                    st.markdown(f"- `{chk}`" if chk.upper().startswith("SELECT") else f"- {chk}")
            st.markdown(
                f"""
                <div class="surface-card accent-left-green" style="margin-top:0.6rem;">
                    <div class="kpi-label">Success Criteria (Exit Condition)</div>
                    <div class="card-body">{html.escape(r.validation_approach.success_criteria)}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        with tab_rb:
            rb1, rb2 = st.columns(2, gap="large")
            with rb1:
                st.markdown("**Rollback Triggers**")
                for trg in r.rollback_considerations.rollback_triggers:
                    st.markdown(f"- 🚨 {trg}")
                st.markdown(
                    f"""
                    <div class="surface-card accent-left-amber" style="margin-top:0.6rem;">
                        <div class="kpi-label">Estimated Rollback Time</div>
                        <div class="card-body">{html.escape(r.rollback_considerations.estimated_rollback_time)}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            with rb2:
                st.markdown("**Ordered Rollback Steps**")
                for i, step in enumerate(r.rollback_considerations.rollback_steps, 1):
                    st.markdown(f"**{i}.** {step}")
                st.markdown(
                    f"""
                    <div class="surface-card" style="margin-top:0.6rem;">
                        <div class="kpi-label">Data Recovery Notes</div>
                        <div class="card-body">{html.escape(r.rollback_considerations.data_recovery_notes)}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

        # --- STAGE 4: Human Approval Gate (Hard Stop) ---
        st.markdown("---")
        st.markdown('<div class="section-title">04 · Human Approval Gate & Change Package</div>', unsafe_allow_html=True)

        if st.session_state.get("decision_flash"):
            st.success(st.session_state["decision_flash"])

        gate_cls = "gate-box gate-box-approved" if pkg.status == "APPROVED_FOR_MANUAL_EXECUTION" else "gate-box"
        integrity_badge = (
            '<span class="pill pill-green">✓ SHA-256 VERIFIED: ALL 4 SYSTEMS UNMODIFIED</span>'
            if pkg.integrity_verified
            else '<span class="pill pill-red">! INTEGRITY MISMATCH DETECTED</span>'
        )
        st.markdown(
            f"""
            <div class="{gate_cls}">
                <div class="hero-row">
                    <div>
                        <strong style="font-size:1.05rem; color:#f8fafc;">🛑 AGENT STOPPED AT HUMAN APPROVAL GATE · Package <code>{html.escape(pkg.package_id)}</code></strong>
                        <div style="font-size:0.86rem; color:#cbd5e1; margin-top:0.25rem;">
                            <code>changes_applied = {pkg.changes_applied}</code> &nbsp;|&nbsp;
                            <code>stopped_at_human_gate = {pkg.stopped_at_human_gate}</code> &nbsp;|&nbsp;
                            Status: <strong>{html.escape(pkg.status)}</strong>
                        </div>
                    </div>
                    {integrity_badge}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        with st.expander("🔐 Cryptographic Integrity Proof (Before vs. After SHA-256 Across Every Investigated System)", expanded=True):
            ic_df = pd.DataFrame(
                [
                    {
                        "Investigated Surface": ic.surface,
                        "SHA-256 Before Run": ic.sha256_before[:20] + "...",
                        "SHA-256 After Run": ic.sha256_after[:20] + "...",
                        "Status": "MATCH (UNMODIFIED)" if ic.unchanged else "CHANGED",
                    }
                    for ic in pkg.integrity_checks
                ]
            )
            st.dataframe(ic_df, use_container_width=True, hide_index=True)

        st.markdown("**Record Human Reviewer Decision** *(Logs governance state only — applies no automated changes)*")
        with st.form("human_approval_form", clear_on_submit=False):
            fc1, fc2, fc3 = st.columns([1.1, 1.0, 1.2])
            with fc1:
                reviewer_name = st.text_input("Reviewer Name", value=pkg.reviewer_name or "", placeholder="e.g., Kiruthika C G")
            with fc2:
                reviewer_role = st.selectbox("Reviewer Role", ["Data Platform Lead", "On-Call SRE", "CAB Approver", "Engineering Manager"])
            with fc3:
                decision_label = st.selectbox(
                    "Decision",
                    [
                        "APPROVED_FOR_MANUAL_EXECUTION",
                        "CHANGES_REQUESTED",
                        "REJECTED",
                    ],
                )
            reviewer_notes = st.text_area(
                "Review Notes / Conditions",
                value=pkg.reviewer_notes or "",
                placeholder="e.g., Approved for manual rollout during maintenance window after reviewing shadow dry-run proof.",
                height=72,
            )
            submitted = st.form_submit_button("✍️ Log Human Gate Decision (No Automated Changes)", type="primary")
            if submitted:
                entry = record_approval_decision(
                    package_id=pkg.package_id,
                    signal_id=pkg.signal.signal_id,
                    decision=decision_label,
                    reviewer_name=reviewer_name,
                    reviewer_role=reviewer_role,
                    reviewer_notes=reviewer_notes,
                    db_sha256=pkg.db_sha256_after,
                )
                pkg.status = decision_label  # type: ignore[assignment]
                pkg.reviewer_name = entry["reviewer_name"]
                pkg.reviewer_role = entry["reviewer_role"]
                pkg.reviewer_notes = entry["reviewer_notes"]
                pkg.decided_at = entry["decided_at"]
                st.session_state["approval_package"] = pkg
                st.session_state["decision_flash"] = (
                    f"Decision '{decision_label}' logged by {entry['reviewer_name']} in approval_decisions.jsonl. "
                    "No changes were applied to platform.db, lineage, logs, or deployments."
                )
                st.rerun()

        e1, e2, e3 = st.columns(3)
        with e1:
            st.download_button(
                "⬇ Export Approval Package (.json)",
                data=pkg.model_dump_json(indent=2),
                file_name=f"approval_package_{pkg.package_id}.json",
                mime="application/json",
                use_container_width=True,
            )
        with e2:
            st.download_button(
                "⬇ Export CAB Brief (.md)",
                data=build_approval_markdown(pkg),
                file_name=f"approval_brief_{pkg.package_id}.md",
                mime="text/markdown",
                use_container_width=True,
            )
        with e3:
            audit_export = st.session_state.get("rca_audit") or get_audit_log()
            st.download_button(
                "⬇ Export Read-Only Audit Trail (.json)",
                data=json.dumps(audit_export, indent=2),
                file_name=f"readonly_audit_{pkg.package_id}.json",
                mime="application/json",
                use_container_width=True,
            )

    # -----------------------------------------------------------------------
    # Bottom Observability & Governance Tabs
    # -----------------------------------------------------------------------
    st.markdown("---")
    tab_audit, tab_ledger, tab_runs, tab_lineage = st.tabs(
        [
            "🔒 Read-Only Audit Trail",
            "📋 Approval Gate Ledger",
            "📊 Pipeline Runs & Metrics",
            "🗺️ Lineage & Deployments",
        ]
    )

    with tab_audit:
        audit_rows = st.session_state.get("rca_audit") or get_audit_log()
        if audit_rows:
            a_df = pd.DataFrame(audit_rows)
            m1, m2, m3 = st.columns(3)
            m1.metric("Total Logged Calls", len(a_df))
            m2.metric("ALLOWED (READ_ONLY)", int((a_df["status"] == "ALLOWED").sum()))
            m3.metric("BLOCKED Write Attempts", int((a_df["status"] == "BLOCKED").sum()))
            st.dataframe(a_df, use_container_width=True, hide_index=True)
        else:
            st.caption("No tool calls recorded yet. Inject a fault and run RCA, or trigger **Test Write-Block Guard**.")

    with tab_ledger:
        decisions = get_approval_decisions()
        if decisions:
            st.dataframe(pd.DataFrame(decisions), use_container_width=True, hide_index=True)
        else:
            st.caption("No human approval decisions logged yet.")

    with tab_runs:
        st.markdown(f"**Latest Job Executions (Batch #{summary['latest_batch']})**")
        if summary.get("latest_runs"):
            st.dataframe(pd.DataFrame(summary["latest_runs"]), use_container_width=True, hide_index=True)
        st.markdown("**Rolling Batch Telemetry (Polars Read-Only Observer)**")
        if not pdf.empty:
            st.dataframe(pdf, use_container_width=True, hide_index=True)

    with tab_lineage:
        lc, dc = st.columns(2, gap="medium")
        with lc:
            st.markdown("**Pipeline Lineage DAG**")
            st.code(
                "payment_gateway_api\n"
                "  └─(payment_ingest_service)──► raw_payments\n"
                "       └─(stg_payments_transform)──► stg_payments\n"
                "            └─(mart_merchant_summary_job)──► mart_merchant_summary\n"
                "                 └─► executive_revenue_dashboard",
                language="text",
            )
            if LINEAGE_PATH.exists():
                with st.expander("Raw lineage.json (Read-Only)"):
                    st.json(json.loads(LINEAGE_PATH.read_text(encoding="utf-8")))
        with dc:
            st.markdown("**Recent Deployments & Config Diffs**")
            if DEPLOYMENTS_PATH.exists():
                deps = json.loads(DEPLOYMENTS_PATH.read_text(encoding="utf-8"))
                st.dataframe(pd.DataFrame(deps[::-1]), use_container_width=True, hide_index=True)


# ---------------------------------------------------------------------------
# PAGE 2: Architecture, Read-Only Guardrails & Calibration Rubric
# ---------------------------------------------------------------------------
else:
    st.markdown(
        """
        <div class="hero-shell">
            <div class="hero-title">🏗️ DQS-RCA Architecture & Governance Model</div>
            <div class="hero-sub">
                Read-only isolation, ephemeral shadow dry-run verification, deterministic confidence calibration, and hard stop at the human approval gate.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    c1, c2, c3, c4 = st.columns(4)
    stages = [
        ("01", "Observe & Detect", "Polars reads SQLite via ?mode=ro, tracks rolling batch baselines, and emits typed AbnormalSignals."),
        ("02", "Investigate & Diagnose", "Agent 1 queries 4 read-only tools; Agent 2 outputs What/Where/Why, evidence & ruled-out hypotheses."),
        ("03", "Remediation & Shadow Dry-Run", "Agent 3 (0 tools) drafts risks, impact, validation & rollback; an isolated ?mode=ro clone tests the fix and self-destructs."),
        ("04", "Human Approval Gate", "Hard stop with changes_applied=False, SHA-256 verification across all 4 surfaces & reviewer ledger."),
    ]
    for col, (num, title, desc) in zip([c1, c2, c3, c4], stages):
        with col:
            st.markdown(
                f"""
                <div class="surface-card">
                    <div class="kpi-label">Stage {num}</div>
                    <div style="font-weight:800; color:#f8fafc; margin-bottom:0.35rem;">{title}</div>
                    <div style="font-size:0.86rem; color:#cbd5e1; line-height:1.5;">{desc}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    st.markdown("### Confidence Calibration Rubric")
    st.dataframe(
        pd.DataFrame(
            [
                {"Audit-Verified Sources": "≥ 3 independent sources", "Range": "85% – 96%", "Level": "High", "Meaning": "Cross-system convergence verified against audit log"},
                {"Audit-Verified Sources": "2 independent sources", "Range": "65% – 84%", "Level": "Medium", "Meaning": "Partial corroboration; secondary surface missing"},
                {"Audit-Verified Sources": "1 independent source", "Range": "35% – 64%", "Level": "Low", "Meaning": "Single-source evidence; requires manual checks"},
                {"Audit-Verified Sources": "0 verified sources", "Range": "15% – 34%", "Level": "Low", "Meaning": "Telemetry gap; agent flags uncertainty"},
            ]
        ),
        use_container_width=True,
        hide_index=True,
    )

    st.markdown("### Defense-in-Depth Read-Only Controls")
    st.markdown(
        """
        1. **No Write Tools Defined:** None of the agents has access to mutating API or shell tools; Agents 2 and 3 run with `tools=[]`.
        2. **SQL Statement Guard (Layer 1):** Only single `SELECT`, `WITH`, or `EXPLAIN` queries pass; comments, stacked queries, and DDL/DML keywords are blocked and logged.
        3. **Database Engine Lock (Layer 2):** Every live connection opens SQLite via `?mode=ro` URI and executes `PRAGMA query_only = ON`.
        4. **Isolated Shadow Dry-Run (Layer 3):** Proposed remediation replays run solely on an ephemeral OS temp clone created via SQLite's read-only backup API, then deleted immediately.
        5. **SHA-256 Composite Snapshot Proof (Layer 4):** All four investigated surfaces (`platform.db`, `lineage.json`, `etl_logs.jsonl`, `deployments.json`) are hashed before and after every run.
        6. **Separate Governance Ledger:** Reviewer approvals write solely to `approval_decisions.jsonl` and trigger no automated changes.
        """
    )
