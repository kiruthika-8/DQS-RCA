from __future__ import annotations

import html
import json
import time
from datetime import datetime

import altair as alt
import pandas as pd
import streamlit as st

from agents.crew_agents import analyze_quality, run_rca_investigation
from core.data_processor import load_data, profile_data
from core.detector import observe_platform
from core.expectations import validate_data
from core.platform_sim import (
    DEPLOYMENTS_PATH,
    LINEAGE_PATH,
    init_platform,
    run_next_batch,
)
from core.readonly_tools import get_audit_log, run_write_block_self_test
from core.schemas import DatasetInfo, QualityResult
from core.scoring import calculate_score, get_category


st.set_page_config(
    page_title="DQS-AI | Read-Only Data Platform RCA & Quality Studio",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)


def inject_custom_css() -> None:
    st.markdown(
        """
        <style>
        /* Layout refinement */
        .block-container {
            padding-top: 2rem;
            padding-bottom: 3rem;
            max-width: 1280px;
        }

        /* Brand Header Banner */
        .hero-banner {
            padding: 1.5rem 1.75rem;
            border-radius: 14px;
            border: 1px solid rgba(148, 163, 184, 0.22);
            background: linear-gradient(
                135deg,
                rgba(37, 99, 235, 0.14) 0%,
                rgba(15, 23, 42, 0.04) 100%
            );
            margin-bottom: 1.5rem;
        }
        .hero-row {
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 0.75rem;
        }
        .hero-title {
            font-size: 1.85rem;
            font-weight: 700;
            margin: 0;
            letter-spacing: -0.02em;
        }
        .hero-subtitle {
            font-size: 0.96rem;
            opacity: 0.8;
            margin-top: 0.35rem;
            margin-bottom: 0;
        }

        /* Metric & Summary Cards */
        .kpi-card {
            padding: 1.15rem 1.25rem;
            border-radius: 12px;
            border: 1px solid rgba(148, 163, 184, 0.2);
            background: rgba(148, 163, 184, 0.06);
            height: 100%;
        }
        .kpi-label {
            font-size: 0.8rem;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            opacity: 0.72;
            margin-bottom: 0.35rem;
        }
        .kpi-value {
            font-size: 1.7rem;
            font-weight: 700;
            line-height: 1.2;
        }
        .kpi-sub {
            font-size: 0.82rem;
            opacity: 0.75;
            margin-top: 0.35rem;
        }

        /* Status Pills */
        .status-pill {
            display: inline-block;
            padding: 0.22rem 0.7rem;
            border-radius: 999px;
            font-size: 0.75rem;
            font-weight: 600;
            letter-spacing: 0.02em;
        }
        .pill-excellent {
            background: rgba(16, 185, 129, 0.16);
            color: #10B981;
            border: 1px solid rgba(16, 185, 129, 0.35);
        }
        .pill-good {
            background: rgba(59, 130, 246, 0.16);
            color: #3B82F6;
            border: 1px solid rgba(59, 130, 246, 0.35);
        }
        .pill-fair {
            background: rgba(245, 158, 11, 0.16);
            color: #F59E0B;
            border: 1px solid rgba(245, 158, 11, 0.35);
        }
        .pill-critical {
            background: rgba(239, 68, 68, 0.16);
            color: #EF4444;
            border: 1px solid rgba(239, 68, 68, 0.35);
        }

        /* Score Hero Card */
        .score-card {
            padding: 1.5rem;
            border-radius: 14px;
            border: 1px solid rgba(148, 163, 184, 0.22);
            background: rgba(148, 163, 184, 0.05);
            margin-bottom: 1rem;
        }
        .score-number {
            font-size: 3rem;
            font-weight: 800;
            line-height: 1;
            margin: 0.4rem 0;
        }

        /* Dimension Card */
        .dim-card {
            padding: 0.9rem 1rem;
            border-radius: 10px;
            border: 1px solid rgba(148, 163, 184, 0.18);
            background: rgba(148, 163, 184, 0.04);
            margin-bottom: 0.65rem;
        }
        .dim-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 0.45rem;
            font-weight: 600;
            font-size: 0.92rem;
        }
        .dim-bar-track {
            width: 100%;
            height: 7px;
            border-radius: 999px;
            background: rgba(148, 163, 184, 0.2);
            overflow: hidden;
        }
        .dim-bar-fill {
            height: 100%;
            border-radius: 999px;
        }

        /* Step / Onboarding Cards */
        .step-card {
            padding: 1.25rem;
            border-radius: 12px;
            border: 1px solid rgba(148, 163, 184, 0.2);
            background: rgba(148, 163, 184, 0.05);
            height: 100%;
        }
        .step-num {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 28px;
            height: 28px;
            border-radius: 50%;
            background: rgba(59, 130, 246, 0.18);
            color: #3B82F6;
            font-weight: 700;
            font-size: 0.85rem;
            margin-bottom: 0.6rem;
        }

        /* AI Insights & RCA Cards */
        .ai-panel {
            padding: 1.4rem 1.6rem;
            border-radius: 12px;
            border: 1px solid rgba(59, 130, 246, 0.3);
            background: rgba(59, 130, 246, 0.06);
        }
        .signal-banner {
            padding: 1.15rem 1.35rem;
            border-radius: 12px;
            border: 1px solid rgba(239, 68, 68, 0.45);
            background: rgba(239, 68, 68, 0.08);
            margin-bottom: 1rem;
        }
        .diag-card {
            padding: 1.1rem 1.3rem;
            border-radius: 12px;
            border: 1px solid rgba(148, 163, 184, 0.22);
            background: rgba(148, 163, 184, 0.05);
            margin-bottom: 0.85rem;
            height: 100%;
        }
        .diag-text {
            font-size: 0.94rem;
            line-height: 1.55;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def get_score_style(score: float) -> tuple[str, str, str]:
    """Return (status_label, hex_color, css_pill_class) for a 0-100 score."""
    if score >= 90:
        return "Excellent", "#10B981", "pill-excellent"
    if score >= 75:
        return "Good", "#3B82F6", "pill-good"
    if score >= 60:
        return "Needs Attention", "#F59E0B", "pill-fair"
    return "Critical", "#EF4444", "pill-critical"


def get_confidence_style(level: str) -> tuple[str, str]:
    """Return (hex_color, css_pill_class) for High/Medium/Low confidence."""
    mapping = {
        "High": ("#10B981", "pill-excellent"),
        "Medium": ("#F59E0B", "pill-fair"),
        "Low": ("#EF4444", "pill-critical"),
    }
    return mapping.get(level, ("#3B82F6", "pill-good"))


def render_kpi_card(label: str, value: str, subtext: str = "") -> None:
    st.markdown(
        f"""
        <div class="kpi-card">
            <div class="kpi-label">{html.escape(label)}</div>
            <div class="kpi-value">{html.escape(value)}</div>
            <div class="kpi-sub">{html.escape(subtext)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def build_dimension_chart(scores: dict) -> alt.LayerChart:
    chart_df = pd.DataFrame(
        [
            {
                "Dimension": dim.replace("_", " ").title(),
                "Score": round(float(val), 1),
                "ScoreLabel": f"{float(val):.1f}%",
                "Status": get_score_style(float(val))[0],
            }
            for dim, val in scores.items()
        ]
    )

    color_scale = alt.Scale(
        domain=["Excellent", "Good", "Needs Attention", "Critical"],
        range=["#10B981", "#3B82F6", "#F59E0B", "#EF4444"],
    )

    bars = (
        alt.Chart(chart_df)
        .mark_bar(cornerRadiusEnd=6, size=26)
        .encode(
            x=alt.X(
                "Score:Q",
                scale=alt.Scale(domain=[0, 112]),
                axis=alt.Axis(title="Quality Score (%)", values=[0, 25, 50, 75, 100]),
            ),
            y=alt.Y(
                "Dimension:N",
                sort="-x",
                axis=alt.Axis(title=None, labelFontSize=13, labelPadding=8),
            ),
            color=alt.Color("Status:N", scale=color_scale, legend=None),
            tooltip=[
                alt.Tooltip("Dimension:N", title="Dimension"),
                alt.Tooltip("Score:Q", title="Score (%)", format=".1f"),
                alt.Tooltip("Status:N", title="Status"),
            ],
        )
    )

    labels = bars.mark_text(align="left", dx=8, fontSize=12, fontWeight="bold").encode(
        text="ScoreLabel:N"
    )

    return (bars + labels).properties(height=310).configure_view(strokeWidth=0)


def build_markdown_report(
    dataset_name: str,
    profile: dict,
    results: dict,
    insights: str | None = None,
) -> str:
    score = float(results["overall_score"])
    category = get_category(score)
    rows = profile.get("rows", 0)
    cols = profile.get("columns", 0)
    dupes = profile.get("duplicate_rows", 0)
    dupe_pct = (dupes / rows * 100) if rows else 0.0

    lines = [
        f"# DQS-AI Data Quality Report — {dataset_name}",
        f"_Generated on {datetime.now().strftime('%Y-%m-%d %H:%M')}_",
        "",
        "## Executive Summary",
        f"- **Overall Data Quality Score:** {score:.1f} / 100 ({category})",
        f"- **Total Records:** {rows:,}",
        f"- **Total Columns:** {cols:,}",
        f"- **Duplicate Rows:** {dupes:,} ({dupe_pct:.2f}%)",
        "",
        "## Seven-Dimension Breakdown",
        "| Dimension | Score | Status |",
        "| :--- | :---: | :--- |",
    ]

    for dim, val in results["dimension_scores"].items():
        status, _, _ = get_score_style(float(val))
        lines.append(f"| {dim.replace('_', ' ').title()} | {float(val):.1f}% | {status} |")

    if insights:
        lines.extend(["", "## Agentic AI Recommendations", str(insights)])

    return "\n".join(lines)


def build_rca_markdown_report(signal, report) -> str:
    lines = [
        f"# DQS-AI Read-Only Root Cause Diagnosis — {report.signal_id}",
        f"_Generated on {datetime.now().strftime('%Y-%m-%d %H:%M')}_",
        "",
        "## Signal Summary",
        f"- **Table:** `{signal.table_name}` (Batch #{signal.batch_id})",
        f"- **Metric:** `{signal.metric_name}` — Observed `{signal.observed_value}` (Expected `{signal.expected_range}`)",
        f"- **Read-Only Verified:** `{report.read_only_verified}` ({report.tool_calls_executed} read-only tool calls)",
        "",
        "## Diagnosis",
        f"- **Confidence:** {report.confidence_level} ({report.confidence_score:.2f}) — {report.confidence_rationale}",
        f"- **What Went Wrong:** {report.what_went_wrong}",
        f"- **Where:** {report.where}",
        f"- **Why:** {report.why}",
        "",
        "## Supporting Read-Only Evidence",
    ]
    for idx, ev in enumerate(report.supporting_evidence, start=1):
        lines.extend(
            [
                f"### Evidence #{idx} [{ev.source.upper()}] ({ev.timestamp})",
                f"- **Tool Call:** `{ev.tool_call}`",
                f"```\n{ev.raw_excerpt}\n```",
            ]
        )

    if report.ruled_out_hypotheses:
        lines.append("## Ruled-Out Hypotheses")
        for hyp in report.ruled_out_hypotheses:
            lines.append(f"- {hyp}")

    return "\n".join(lines)


def reset_analysis_state() -> None:
    for key in ["results", "insights", "df", "profile", "dataset_info", "file_sig"]:
        st.session_state.pop(key, None)


def reset_rca_state() -> None:
    st.session_state["rca_report"] = None
    st.session_state["rca_audit"] = []
    st.session_state["rca_signal"] = None
    st.session_state["rca_duration_sec"] = 0.0


# Initialize RCA session defaults
for _k, _v in {
    "rca_report": None,
    "rca_audit": [],
    "rca_signal": None,
    "rca_duration_sec": 0.0,
    "write_test_result": None,
}.items():
    if _k not in st.session_state:
        st.session_state[_k] = _v


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
inject_custom_css()

with st.sidebar:
    st.markdown("## 🛡️ DQS-AI")
    st.caption("Read-Only Data Platform RCA & Quality Studio")
    st.markdown("---")

    page = st.radio(
        "Workspace",
        ["Live Platform RCA", "About & Methodology"],
        label_visibility="collapsed",
    )

    st.markdown("---")

    if page == "Live Platform RCA":
        init_platform(reset=False)

        st.markdown("##### Live Platform Controls")
        if st.button("🔄 Reset (5 Healthy Batches)", use_container_width=True):
            init_platform(reset=True)
            reset_rca_state()
            st.rerun()

        if st.button("▶️ Run Next Healthy Batch", use_container_width=True):
            run_next_batch("healthy")
            reset_rca_state()
            st.rerun()

        st.markdown("---")
        st.markdown("##### ⚡ Chaos Fault Injector")
        st.caption("Trigger a live multi-system incident across DB, ETL logs & deployments.")

        if st.button("🧬 Schema Drift (Null Spike)", type="primary", use_container_width=True):
            run_next_batch("schema_drift_nulls")
            reset_rca_state()
            st.rerun()

        if st.button("🌪️ Duplicate Storm", type="primary", use_container_width=True):
            run_next_batch("duplicate_storm")
            reset_rca_state()
            st.rerun()

        if st.button("💥 ETL Crash (Stale Mart)", type="primary", use_container_width=True):
            run_next_batch("etl_crash_stale")
            reset_rca_state()
            st.rerun()

        st.markdown("---")
        st.markdown("##### 🔒 Read-Only Safety Proof")
        if st.button("🛡️ Run Write-Block Self-Test", use_container_width=True):
            st.session_state["write_test_result"] = run_write_block_self_test()

        if st.session_state["write_test_result"]:
            wt = st.session_state["write_test_result"]
            if wt["layer1_sql_guard_blocked"] and wt["layer2_db_engine_blocked"]:
                st.success("Blocked at both layers (0 mutations)")
            else:
                st.error("Write-block check failed")
            with st.expander("Block Evidence", expanded=True):
                st.code(wt["attempted_sql"], language="sql")
                st.caption(f"**Layer 1 (SQL Guard):** {wt['layer1_message']}")
                st.caption(f"**Layer 2 (SQLite mode=ro):** {wt['layer2_message']}")

    elif page == "Static CSV Audit":
        if "dataset_info" in st.session_state and "profile" in st.session_state:
            info = st.session_state["dataset_info"]
            prof = st.session_state["profile"]
            st.markdown("##### Active Dataset")
            st.caption(f"**File:** `{info.dataset_name}`")
            st.caption(f"**Rows:** {prof['rows']:,}  |  **Cols:** {prof['columns']}")

            if "results" in st.session_state:
                s = float(st.session_state["results"]["overall_score"])
                _, _, pill = get_score_style(s)
                st.markdown(
                    f'<span class="status-pill {pill}">Score: {s:.1f}/100 ({get_category(s)})</span>',
                    unsafe_allow_html=True,
                )

            st.markdown("")
            if st.button("Clear Session", use_container_width=True):
                reset_analysis_state()
                st.rerun()
            st.markdown("---")

        st.markdown("##### Score Thresholds")
        st.markdown(
            """
            <div style="font-size: 0.82rem; line-height: 1.9;">
                <span class="status-pill pill-excellent">90–100</span> Excellent<br>
                <span class="status-pill pill-good">75–89</span> Good<br>
                <span class="status-pill pill-fair">60–74</span> Needs Attention<br>
                <span class="status-pill pill-critical">&lt; 60</span> Critical Risk
            </div>
            """,
            unsafe_allow_html=True,
        )

    else:
        st.markdown("##### Read-Only Guarantee")
        st.caption(
            "1. SQL AST/Keyword Guard (SELECT only)\n"
            "2. SQLite URI `?mode=ro` + `PRAGMA query_only=ON`\n"
            "3. Immutable Audit Trail (`readonly_audit.jsonl`)"
        )


# ---------------------------------------------------------------------------
# PAGE 1: Live Platform RCA (Default — Level 01 Challenge)
# ---------------------------------------------------------------------------
if page == "Live Platform RCA":
    signals, metrics_df, summary = observe_platform()
    pdf = pd.DataFrame(metrics_df.to_dicts()) if metrics_df.height > 0 else pd.DataFrame()

    is_healthy = summary["status"] == "HEALTHY"
    status_pill = (
        '<span class="status-pill pill-good">● PLATFORM HEALTHY</span>'
        if is_healthy
        else f'<span class="status-pill pill-critical">▲ {len(signals)} ANOMALY SIGNAL(S) ACTIVE</span>'
    )

    st.markdown(
        f"""
        <div class="hero-banner">
            <div class="hero-row">
                <div>
                    <div class="hero-title">🛡️ Autonomous Read-Only Data Platform RCA</div>
                    <p class="hero-subtitle">
                        Observe & Detect (Polars) → Investigate Upstream (Lineage • SQL • Logs • Deployments) → Calibrated Root Cause Diagnosis
                    </p>
                </div>
                <div style="display:flex; gap:0.5rem; align-items:center; flex-wrap:wrap;">
                    <span class="status-pill pill-excellent">🔒 STRICT READ-ONLY</span>
                    {status_pill}
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Top Live Telemetry KPI Strip
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card(
            "Latest Batch",
            f"Batch #{summary['latest_batch']}",
            f"Mart rows: {summary['latest_mart_txns']:,}",
        )
    with k2:
        render_kpi_card(
            "Null Amount Rate",
            f"{summary['latest_null_pct']:.1f}%",
            "Downstream mart_merchant_summary",
        )
    with k3:
        render_kpi_card(
            "Duplicate Txn Rate",
            f"{summary['latest_dup_pct']:.1f}%",
            "Upstream raw_payments ingestion",
        )
    with k4:
        lag = int(summary["mart_lag_sec"])
        lag_sub = "Within 300s SLA" if lag <= 300 else "SLA BREACHED (>300s)"
        render_kpi_card("Mart Freshness Lag", f"{lag}s", lag_sub)

    st.markdown("")

    # Live Telemetry Charts
    if not pdf.empty:
        c1, c2 = st.columns(2)
        with c1:
            vol_chart = (
                alt.Chart(pdf)
                .mark_area(
                    line={"color": "#3B82F6"},
                    color="rgba(59, 130, 246, 0.18)",
                    point=True,
                )
                .encode(
                    x=alt.X("batch_id:O", title="Batch ID"),
                    y=alt.Y("mart_txn_count:Q", title="Downstream Mart Rows"),
                    tooltip=["batch_id", "raw_row_count", "mart_txn_count", "mart_total_amount"],
                )
                .properties(title="Downstream Mart Volume by Batch", height=230)
                .configure_view(strokeWidth=0)
            )
            st.altair_chart(vol_chart, use_container_width=True)

        with c2:
            rate_df = pdf.melt(
                id_vars=["batch_id"],
                value_vars=["null_amount_pct", "duplicate_pct"],
                var_name="Metric",
                value_name="Percent",
            )
            rate_chart = (
                alt.Chart(rate_df)
                .mark_line(point=True, strokeWidth=2.5)
                .encode(
                    x=alt.X("batch_id:O", title="Batch ID"),
                    y=alt.Y("Percent:Q", title="Anomaly Rate (%)"),
                    color=alt.Color(
                        "Metric:N",
                        scale=alt.Scale(
                            domain=["null_amount_pct", "duplicate_pct"],
                            range=["#EF4444", "#F59E0B"],
                        ),
                    ),
                    tooltip=["batch_id", "Metric", "Percent"],
                )
                .properties(title="Quality Drift Signals (Null % & Duplicate %)", height=230)
                .configure_view(strokeWidth=0)
            )
            st.altair_chart(rate_chart, use_container_width=True)

    st.markdown("---")
    st.subheader("1. Observe & Detect — Active Abnormal Signals")

    if not signals:
        st.info(
            "All live metrics on `mart_merchant_summary` are within rolling baselines. "
            "Trigger an incident using the **⚡ Chaos Fault Injector** in the sidebar to watch the read-only RCA agent investigate."
        )
    else:
        selected_idx = 0
        if len(signals) > 1:
            selected_idx = st.selectbox(
                "Select Abnormal Signal to Investigate",
                options=list(range(len(signals))),
                format_func=lambda i: f"{signals[i].signal_id} — {signals[i].metric_name} on {signals[i].table_name}",
            )
        active_signal = signals[selected_idx]

        st.markdown(
            f"""
            <div class="signal-banner">
                <div class="hero-row">
                    <strong>🚨 {html.escape(active_signal.signal_id)} · {html.escape(active_signal.severity.upper())}</strong>
                    <span style="font-size:0.82rem; opacity:0.8;">Detected at {html.escape(active_signal.detected_at)}</span>
                </div>
                <div style="margin-top:0.5rem; font-size:0.95rem;">{html.escape(active_signal.summary)}</div>
                <div style="margin-top:0.55rem; font-size:0.84rem; opacity:0.85;">
                    <strong>Table:</strong> <code>{html.escape(active_signal.table_name)}</code> &nbsp;|&nbsp;
                    <strong>Metric:</strong> <code>{html.escape(active_signal.metric_name)}</code> &nbsp;|&nbsp;
                    <strong>Expected:</strong> <code>{html.escape(active_signal.expected_range)}</code> &nbsp;|&nbsp;
                    <strong>Observed:</strong> <code>{html.escape(active_signal.observed_value)}</code>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if st.button("🔎 Run Read-Only Root Cause Investigation", type="primary", use_container_width=True):
            with st.spinner("Investigating lineage, read-only SQLite tables (mode=ro), ETL logs, and deployments..."):
                t0 = time.perf_counter()
                report, audit_entries = run_rca_investigation(active_signal)
                st.session_state["rca_duration_sec"] = round(time.perf_counter() - t0, 2)
                st.session_state["rca_report"] = report
                st.session_state["rca_audit"] = audit_entries
                st.session_state["rca_signal"] = active_signal

    # Stage 2 & 3: Evidence-Backed Root Cause Diagnosis
    report = st.session_state.get("rca_report")
    diagnosed_signal = st.session_state.get("rca_signal")

    if report is not None:
        st.markdown("---")
        st.subheader("2. Root Cause Diagnosis & Supporting Evidence")

        conf_color, conf_pill = get_confidence_style(report.confidence_level)
        left_d, right_d = st.columns([1.15, 1.85], gap="large")

        with left_d:
            st.markdown(
                f"""
                <div class="score-card">
                    <div class="kpi-label">Calibrated Confidence</div>
                    <div class="score-number" style="color: {conf_color};">
                        {int(report.confidence_score * 100)}<span style="font-size:1.3rem; opacity:0.6;">%</span>
                    </div>
                    <span class="status-pill {conf_pill}">{html.escape(report.confidence_level)} Confidence</span>
                    &nbsp;
                    <span class="status-pill pill-excellent">🔒 Read-Only Verified</span>
                </div>
                """,
                unsafe_allow_html=True,
            )
            st.progress(min(max(report.confidence_score, 0.0), 1.0))
            st.caption(report.confidence_rationale)

            st.markdown(
                f"""
                <div class="kpi-card" style="margin-top:0.75rem;">
                    <div class="kpi-label">Investigation Telemetry</div>
                    <div style="font-size:0.9rem; line-height:1.8;">
                        <strong>Read-Only Tool Calls:</strong> {report.tool_calls_executed}<br>
                        <strong>Evidence Items Cited:</strong> {len(report.supporting_evidence)}<br>
                        <strong>Investigation Time:</strong> {st.session_state['rca_duration_sec']}s
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        with right_d:
            st.markdown(
                f"""
                <div class="diag-card">
                    <div class="kpi-label">What Went Wrong</div>
                    <div class="diag-text">{html.escape(report.what_went_wrong)}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            st.markdown(
                f"""
                <div class="diag-card">
                    <div class="kpi-label">Where (Originating Service / Table)</div>
                    <div class="diag-text">{html.escape(report.where)}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            st.markdown(
                f"""
                <div class="diag-card">
                    <div class="kpi-label">Why (End-to-End Causal Chain)</div>
                    <div class="diag-text">{html.escape(report.why)}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        st.markdown("#### 🧾 Supporting Read-Only Evidence")
        for idx, ev in enumerate(report.supporting_evidence, start=1):
            with st.expander(f"Evidence #{idx} — [{ev.source.upper()}] {ev.tool_call[:90]}", expanded=(idx <= 2)):
                st.caption(f"Source: `{ev.source}` | Timestamp: `{ev.timestamp}`")
                st.markdown("**Exact Read-Only Tool Call:**")
                st.code(ev.tool_call, language="sql" if ev.source == "database" else "text")
                st.markdown("**Verbatim Excerpt:**")
                st.code(ev.raw_excerpt, language="json")

        if report.ruled_out_hypotheses:
            st.markdown("#### 🚫 Ruled-Out Hypotheses")
            for hyp in report.ruled_out_hypotheses:
                st.markdown(f"- {hyp}")

        exp1, exp2, _ = st.columns([1.2, 1.2, 2.6])
        with exp1:
            st.download_button(
                "⬇ Export Diagnosis (.json)",
                data=report.model_dump_json(indent=2),
                file_name=f"rca_diagnosis_{report.signal_id}.json",
                mime="application/json",
                use_container_width=True,
            )
        with exp2:
            if diagnosed_signal is not None:
                st.download_button(
                    "⬇ Export Report (.md)",
                    data=build_rca_markdown_report(diagnosed_signal, report),
                    file_name=f"rca_report_{report.signal_id}.md",
                    mime="text/markdown",
                    use_container_width=True,
                )

    # Transparency & Audit Tabs
    st.markdown("---")
    tab_audit, tab_runs, tab_lineage = st.tabs(
        ["🔒 Read-Only Audit Trail", "📊 Pipeline Runs & Metrics", "🗺️ Lineage & Deployments"]
    )

    with tab_audit:
        audit_rows = st.session_state.get("rca_audit") or get_audit_log()
        if audit_rows:
            st.dataframe(pd.DataFrame(audit_rows), use_container_width=True, hide_index=True)
            st.download_button(
                "⬇ Download Read-Only Audit Log (.json)",
                data=json.dumps(audit_rows, indent=2),
                file_name="readonly_audit_log.json",
                mime="application/json",
            )
        else:
            st.caption(
                "No read-only tool calls recorded yet. Inject a fault and run an RCA investigation "
                "or click **🛡️ Run Write-Block Self-Test** in the sidebar."
            )

    with tab_runs:
        st.markdown(f"**Latest Job Executions (Batch #{summary['latest_batch']})**")
        if summary.get("latest_runs"):
            st.dataframe(pd.DataFrame(summary["latest_runs"]), use_container_width=True, hide_index=True)
        st.markdown("**Rolling Batch Telemetry (Polars Read-Only Observer)**")
        if not pdf.empty:
            st.dataframe(pdf, use_container_width=True, hide_index=True)

    with tab_lineage:
        col_l, col_d = st.columns(2)
        with col_l:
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
        with col_d:
            st.markdown("**Recent Deployments & Config Diffs**")
            if DEPLOYMENTS_PATH.exists():
                deps = json.loads(DEPLOYMENTS_PATH.read_text(encoding="utf-8"))
                st.dataframe(pd.DataFrame(deps[::-1]), use_container_width=True, hide_index=True)


# ---------------------------------------------------------------------------
# PAGE 2: Static CSV Audit (Original DQS-AI Studio Preserved)
# ---------------------------------------------------------------------------
elif page == "Static CSV Audit":
    st.markdown(
        """
        <div class="hero-banner">
            <div class="hero-title">🛡️ DQS-AI Payment Data Quality Studio</div>
            <p class="hero-subtitle">
                Upload a payment CSV to audit data health across seven dimensions and generate AI-driven remediation plans.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.container(border=True):
        up_col, action_col = st.columns([3, 1], vertical_alignment="bottom")
        with up_col:
            uploaded_file = st.file_uploader(
                "Upload Payment Dataset (CSV)",
                type=["csv"],
                help="Drag and drop a payment CSV file to begin profiling and quality scoring.",
            )
        with action_col:
            run_clicked = st.button(
                "▶ Run Quality Analysis",
                type="primary",
                use_container_width=True,
                disabled=uploaded_file is None,
            )

    if uploaded_file is None:
        st.markdown("")
        c1, c2, c3 = st.columns(3)
        with c1:
            st.markdown(
                """
                <div class="step-card">
                    <div class="step-num">1</div>
                    <div style="font-weight: 700; margin-bottom: 0.3rem;">Upload Dataset</div>
                    <div style="font-size: 0.88rem; opacity: 0.78;">
                        Drop any payment CSV above for instant high-speed profiling with Polars.
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with c2:
            st.markdown(
                """
                <div class="step-card">
                    <div class="step-num">2</div>
                    <div style="font-weight: 700; margin-bottom: 0.3rem;">Run 7-Dimension Audit</div>
                    <div style="font-size: 0.88rem; opacity: 0.78;">
                        Automatically score completeness, uniqueness, accuracy, validity, and more.
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with c3:
            st.markdown(
                """
                <div class="step-card">
                    <div class="step-num">3</div>
                    <div style="font-weight: 700; margin-bottom: 0.3rem;">Review AI Action Plan</div>
                    <div style="font-size: 0.88rem; opacity: 0.78;">
                        Generate tailored CrewAI recommendations and export an executive report.
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
    else:
        try:
            file_sig = f"{uploaded_file.name}_{uploaded_file.size}"
            if st.session_state.get("file_sig") != file_sig:
                with st.spinner("Profiling dataset..."):
                    df = load_data(uploaded_file)
                    profile = profile_data(df)
                    dataset_info = DatasetInfo(
                        dataset_name=uploaded_file.name,
                        total_rows=df.height,
                        columns=df.columns,
                    )
                    st.session_state["file_sig"] = file_sig
                    st.session_state["df"] = df
                    st.session_state["profile"] = profile
                    st.session_state["dataset_info"] = dataset_info
                    st.session_state.pop("results", None)
                    st.session_state.pop("insights", None)

            df = st.session_state["df"]
            profile = st.session_state["profile"]

            if run_clicked:
                with st.spinner("Running Great Expectations validation suite..."):
                    validation_results = validate_data(df)
                    overall_score, dimension_scores = calculate_score(validation_results)
                    result_model = QualityResult(
                        dataset_name=uploaded_file.name,
                        overall_score=overall_score,
                        dimension_scores=dimension_scores,
                        recommendations=[],
                    )
                    st.session_state["results"] = result_model.model_dump()
                    st.session_state.pop("insights", None)

            total_rows = profile.get("rows", 0)
            total_cols = profile.get("columns", 0)
            duplicate_rows = profile.get("duplicate_rows", 0)
            dup_rate = (duplicate_rows / total_rows * 100) if total_rows else 0.0
            has_results = "results" in st.session_state

            st.markdown("")
            k1, k2, k3, k4 = st.columns(4)
            with k1:
                render_kpi_card("Total Records", f"{total_rows:,}", uploaded_file.name)
            with k2:
                render_kpi_card("Total Columns", f"{total_cols:,}", "Detected schema fields")
            with k3:
                dup_label = "No duplicates detected" if duplicate_rows == 0 else f"{dup_rate:.2f}% of dataset"
                render_kpi_card("Duplicate Rows", f"{duplicate_rows:,}", dup_label)
            with k4:
                if has_results:
                    sc = float(st.session_state["results"]["overall_score"])
                    render_kpi_card("Overall DQS", f"{sc:.1f} / 100", f"Category: {get_category(sc)}")
                else:
                    render_kpi_card("Audit Status", "Ready", "Click Run Quality Analysis")

            st.markdown("")

            tab_score, tab_ai, tab_preview = st.tabs(
                [
                    "📊 Quality Scorecard",
                    "🤖 AI Recommendations",
                    "🔍 Dataset Preview & Schema",
                ]
            )

            with tab_score:
                if not has_results:
                    st.info(
                        "Your dataset is profiled and ready. Click **▶ Run Quality Analysis** above to calculate your seven-dimension Data Quality Score."
                    )
                else:
                    results = st.session_state["results"]
                    scores = results["dimension_scores"]
                    score = float(results["overall_score"])
                    category = get_category(score)
                    status_label, status_color, pill_class = get_score_style(score)

                    left_col, right_col = st.columns([1.15, 1.85], gap="large")

                    with left_col:
                        st.markdown(
                            f"""
                            <div class="score-card">
                                <div class="kpi-label">Overall Data Quality Score</div>
                                <div class="score-number" style="color: {status_color};">
                                    {score:.1f}<span style="font-size: 1.3rem; opacity: 0.6;">/100</span>
                                </div>
                                <span class="status-pill {pill_class}">{category} · {status_label}</span>
                            </div>
                            """,
                            unsafe_allow_html=True,
                        )
                        st.progress(min(max(score / 100.0, 0.0), 1.0))

                        if scores:
                            sorted_dims = sorted(scores.items(), key=lambda x: float(x[1]))
                            weakest_dim, weakest_val = sorted_dims[0]
                            strongest_dim, strongest_val = sorted_dims[-1]
                            passing_count = sum(1 for v in scores.values() if float(v) >= 80)

                            st.markdown("")
                            st.markdown(
                                f"""
                                <div class="kpi-card">
                                    <div class="kpi-label">Executive Highlights</div>
                                    <div style="font-size: 0.9rem; line-height: 1.8;">
                                        <strong>Passing Dimensions (≥80%):</strong> {passing_count} of {len(scores)}<br>
                                        <strong>Strongest Area:</strong> {strongest_dim.replace('_', ' ').title()} ({float(strongest_val):.1f}%)<br>
                                        <strong>Priority Focus:</strong> {weakest_dim.replace('_', ' ').title()} ({float(weakest_val):.1f}%)
                                    </div>
                                </div>
                                """,
                                unsafe_allow_html=True,
                            )

                    with right_col:
                        st.subheader("Seven-Dimension Performance")
                        if scores:
                            st.altair_chart(build_dimension_chart(scores), use_container_width=True)

                    st.markdown("---")
                    st.subheader("Dimension Breakdown")

                    dim_cols = st.columns(2)
                    for idx, (dim_name, dim_val) in enumerate(
                        sorted(scores.items(), key=lambda x: float(x[1]))
                    ):
                        val_f = float(dim_val)
                        d_label, d_color, d_pill = get_score_style(val_f)
                        bar_width = min(max(val_f, 0.0), 100.0)
                        with dim_cols[idx % 2]:
                            st.markdown(
                                f"""
                                <div class="dim-card">
                                    <div class="dim-header">
                                        <span>{dim_name.replace('_', ' ').title()}</span>
                                        <span>
                                            <span style="margin-right: 0.5rem;">{val_f:.1f}%</span>
                                            <span class="status-pill {d_pill}">{d_label}</span>
                                        </span>
                                    </div>
                                    <div class="dim-bar-track">
                                        <div class="dim-bar-fill" style="width: {bar_width}%; background: {d_color};"></div>
                                    </div>
                                </div>
                                """,
                                unsafe_allow_html=True,
                            )

                    st.markdown("---")
                    exp1, exp2, _ = st.columns([1.2, 1.2, 2.6])
                    md_report = build_markdown_report(
                        uploaded_file.name,
                        profile,
                        results,
                        st.session_state.get("insights"),
                    )
                    with exp1:
                        st.download_button(
                            "⬇ Download Report (.md)",
                            data=md_report,
                            file_name=f"dqs_report_{uploaded_file.name.rsplit('.', 1)[0]}.md",
                            mime="text/markdown",
                            use_container_width=True,
                        )
                    with exp2:
                        st.download_button(
                            "⬇ Download Results (.json)",
                            data=json.dumps(results, indent=2),
                            file_name=f"dqs_results_{uploaded_file.name.rsplit('.', 1)[0]}.json",
                            mime="application/json",
                            use_container_width=True,
                        )

            with tab_ai:
                if not has_results:
                    st.info("Run the Data Quality Analysis first to unlock AI-powered remediation insights.")
                else:
                    results = st.session_state["results"]
                    scores = results["dimension_scores"]
                    score = float(results["overall_score"])

                    header_col, btn_col = st.columns([3, 1.1], vertical_alignment="center")
                    with header_col:
                        st.subheader("Agentic AI Remediation Plan")
                        st.caption(
                            "CrewAI agents analyze your lowest-scoring dimensions and recommend targeted fixes."
                        )
                    with btn_col:
                        ask_ai = st.button(
                            "✨ Generate AI Insights",
                            type="primary",
                            use_container_width=True,
                        )

                    if ask_ai:
                        with st.spinner("AI agents are diagnosing quality gaps and drafting recommendations..."):
                            insights = analyze_quality(scores, score)
                            st.session_state["insights"] = str(insights)

                    if "insights" in st.session_state:
                        st.markdown('<div class="ai-panel">', unsafe_allow_html=True)
                        st.markdown(st.session_state["insights"])
                        st.markdown("</div>", unsafe_allow_html=True)

                        st.markdown("")
                        st.download_button(
                            "⬇ Download Full Executive Report (with AI Insights)",
                            data=build_markdown_report(
                                uploaded_file.name,
                                profile,
                                results,
                                st.session_state["insights"],
                            ),
                            file_name=f"dqs_full_report_{uploaded_file.name.rsplit('.', 1)[0]}.md",
                            mime="text/markdown",
                        )
                    else:
                        st.markdown(
                            """
                            <div class="kpi-card" style="margin-top: 0.75rem;">
                                <div style="font-weight: 600; margin-bottom: 0.3rem;">Ready to Analyze</div>
                                <div style="font-size: 0.88rem; opacity: 0.8;">
                                    Click <strong>✨ Generate AI Insights</strong> to receive root-cause diagnostics,
                                    prioritized remediation steps, and data governance recommendations tailored to this score.
                                </div>
                            </div>
                            """,
                            unsafe_allow_html=True,
                        )

            with tab_preview:
                prev_col, ctrl_col = st.columns([3, 1], vertical_alignment="center")
                with prev_col:
                    st.subheader("Sample Records")
                with ctrl_col:
                    preview_rows = st.selectbox(
                        "Rows to preview",
                        options=[10, 25, 50, 100],
                        index=0,
                    )

                st.dataframe(
                    df.head(preview_rows).to_pandas(),
                    use_container_width=True,
                    hide_index=True,
                )

                with st.expander("View Column Schema", expanded=False):
                    schema_df = pd.DataFrame(
                        [
                            {"Column Name": col, "Detected Type": str(dtype)}
                            for col, dtype in df.schema.items()
                        ]
                    )
                    st.dataframe(schema_df, use_container_width=True, hide_index=True)

        except Exception as error:
            st.error(f"Unable to process dataset: {error}")


# ---------------------------------------------------------------------------
# PAGE 3: About & Methodology
# ---------------------------------------------------------------------------
else:
    st.markdown(
        """
        <div class="hero-banner">
            <div class="hero-title">🛡️ About DQS-AI</div>
            <p class="hero-subtitle">
                Autonomous read-only Root Cause Analysis for live data platforms plus seven-dimension payment quality auditing.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.subheader("1. Read-Only Live Data Platform RCA Workflow")
    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown(
            """
            <div class="step-card">
                <div class="step-num">1</div>
                <div style="font-weight: 700; margin-bottom: 0.3rem;">Observe & Detect</div>
                <div style="font-size: 0.88rem; opacity: 0.8;">
                    Polars continuously monitors rolling batch baselines on <code>mart_merchant_summary</code> and emits typed Pydantic <code>AbnormalSignal</code> events.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            """
            <div class="step-card">
                <div class="step-num">2</div>
                <div style="font-weight: 700; margin-bottom: 0.3rem;">Read-Only Investigation</div>
                <div style="font-size: 0.88rem; opacity: 0.8;">
                    CrewAI agents traverse upstream lineage, query SQLite in strict <code>?mode=ro</code> + <code>PRAGMA query_only=ON</code>, grep ETL logs, and inspect recent deployments.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            """
            <div class="step-card">
                <div class="step-num">3</div>
                <div style="font-weight: 700; margin-bottom: 0.3rem;">Calibrated Diagnosis</div>
                <div style="font-size: 0.88rem; opacity: 0.8;">
                    Outputs What / Where / Why, verbatim evidence snippets, ruled-out hypotheses, and confidence deterministically calibrated by independent corroborating sources.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown("")
    st.subheader("2. Seven Quality Dimensions (Static CSV Audit)")

    dimensions_guide = [
        ("Completeness", "Detects missing, null, or blank values across mandatory transaction fields."),
        ("Uniqueness", "Identifies duplicate transaction records and redundant keys."),
        ("Accuracy", "Verifies transaction values conform to expected business and numeric bounds."),
        ("Consistency", "Checks cross-field alignment and uniform formatting across records."),
        ("Validity", "Ensures values adhere to accepted formats, categories, and schemas."),
        ("Timeliness", "Evaluates whether transaction timestamps fall within expected windows."),
        ("Integrity", "Validates relational consistency between entities such as customer and merchant IDs."),
    ]

    cols = st.columns(2)
    for idx, (title, desc) in enumerate(dimensions_guide):
        with cols[idx % 2]:
            st.markdown(
                f"""
                <div class="kpi-card" style="margin-bottom: 0.75rem;">
                    <div style="font-weight: 700; font-size: 0.98rem; margin-bottom: 0.25rem;">{title}</div>
                    <div style="font-size: 0.86rem; opacity: 0.8;">{desc}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )