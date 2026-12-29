from __future__ import annotations

import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.platform_sim import DB_PATH
from core.readonly_tools import _record_audit, compute_file_sha256
from core.schemas import (
    AbnormalSignal,
    DryRunCheckResult,
    DryRunMetricDelta,
    DryRunReport,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _fmt_currency_delta(diff: float) -> str:
    return f"+${diff:,.2f}" if diff >= 0 else f"-${abs(diff):,.2f}"


def _capture_batch_stats(conn: sqlite3.Connection, batch_id: int) -> dict[str, Any]:
    raw_row = conn.execute(
        """
        SELECT
            COUNT(*) AS raw_rows,
            COUNT(DISTINCT txn_id) AS raw_unique_txns
        FROM raw_payments
        WHERE batch_id = ?
        """,
        (batch_id,),
    ).fetchone()

    expected_unique_amt = conn.execute(
        """
        SELECT COALESCE(SUM(r.amount), 0.0)
        FROM (
            SELECT txn_id, MIN(rowid) AS first_rid
            FROM raw_payments
            WHERE batch_id = ?
            GROUP BY txn_id
        ) u
        JOIN raw_payments r ON r.rowid = u.first_rid
        """,
        (batch_id,),
    ).fetchone()[0]

    stg_row = conn.execute(
        """
        SELECT
            COUNT(*) AS stg_rows,
            COUNT(DISTINCT txn_id) AS stg_unique_txns,
            COALESCE(SUM(CASE WHEN amount IS NULL THEN 1 ELSE 0 END), 0) AS stg_nulls
        FROM stg_payments
        WHERE batch_id = ?
        """,
        (batch_id,),
    ).fetchone()

    mart_row = conn.execute(
        """
        SELECT
            COALESCE(SUM(txn_count), 0) AS mart_rows,
            COALESCE(SUM(total_amount), 0.0) AS mart_total_amount,
            COALESCE(SUM(null_amount_count), 0) AS mart_nulls
        FROM mart_merchant_summary
        WHERE batch_id = ?
        """,
        (batch_id,),
    ).fetchone()

    stg_rows = int(stg_row[0] or 0)
    stg_unique = int(stg_row[1] or 0)
    mart_rows = int(mart_row[0] or 0)
    mart_nulls = int(mart_row[2] or 0)

    null_pct = round((mart_nulls / mart_rows * 100.0), 2) if mart_rows > 0 else 0.0
    dup_pct = round(((stg_rows - stg_unique) / stg_rows * 100.0), 2) if stg_rows > 0 else 0.0

    return {
        "raw_rows": int(raw_row[0] or 0),
        "raw_unique_txns": int(raw_row[1] or 0),
        "expected_unique_amount": round(float(expected_unique_amt or 0.0), 2),
        "stg_rows": stg_rows,
        "stg_unique_txns": stg_unique,
        "stg_nulls": int(stg_row[2] or 0),
        "mart_rows": mart_rows,
        "mart_total_amount": round(float(mart_row[1] or 0.0), 2),
        "mart_nulls": mart_nulls,
        "null_pct": null_pct,
        "dup_pct": dup_pct,
    }


def run_shadow_dryrun(signal: AbnormalSignal) -> DryRunReport:
    """
    Clones platform.db via SQLite's read-only URI (?mode=ro) into an isolated ephemeral
    temp directory, simulates the recommended remediation on the clone only, verifies
    post-change assertions, destroys the temp clone, and proves live DB SHA-256 unchanged.
    """
    batch_id = signal.batch_id
    metric_name = signal.metric_name
    now_ts = _utc_now()
    hash_before = compute_file_sha256(DB_PATH)
    sql_log: list[str] = []

    with tempfile.TemporaryDirectory(prefix="dqs_rca_shadow_") as tmpdir:
        shadow_db = Path(tmpdir) / "shadow_platform.db"

        # Read-only online backup from live DB -> ephemeral shadow clone
        ro_uri = f"{DB_PATH.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(ro_uri, uri=True, timeout=3.0)) as src, closing(
            sqlite3.connect(shadow_db)
        ) as dst:
            src.execute("PRAGMA query_only = ON;")
            src.backup(dst)

        with closing(sqlite3.connect(shadow_db)) as conn:
            before = _capture_batch_stats(conn, batch_id)

            conn.execute("BEGIN IMMEDIATE;")
            conn.execute("DELETE FROM stg_payments WHERE batch_id = ?", (batch_id,))
            conn.execute("DELETE FROM mart_merchant_summary WHERE batch_id = ?", (batch_id,))
            sql_log.extend(
                [
                    f"DELETE FROM stg_payments WHERE batch_id = {batch_id};",
                    f"DELETE FROM mart_merchant_summary WHERE batch_id = {batch_id};",
                ]
            )

            if metric_name == "volume_and_duplicate_pct":
                fault_class = "Duplicate Storm — Idempotent Deduplication Replay"
                ins_stg_sql = (
                    "INSERT INTO stg_payments (batch_id, txn_id, customer, merchant, category, amount, fraud, processed_at)\n"
                    "SELECT r.batch_id, r.txn_id, r.customer, r.merchant, r.category, r.amount, r.fraud, :ts\n"
                    "FROM raw_payments r\n"
                    "JOIN (SELECT MIN(rowid) AS first_rid FROM raw_payments WHERE batch_id = :b GROUP BY txn_id) d\n"
                    "  ON r.rowid = d.first_rid;"
                )
                conn.execute(ins_stg_sql, {"ts": now_ts, "b": batch_id})
                sql_log.append(ins_stg_sql.replace(":b", str(batch_id)).replace(":ts", f"'{now_ts}'"))
            else:
                fault_class = (
                    "Schema Drift — COALESCE(txn_amount, amount) Backfill Replay"
                    if metric_name == "null_amount_pct"
                    else "ETL Crash Recovery — Pool Restored & Stalled Batch Replay"
                )
                ins_stg_sql = (
                    "INSERT INTO stg_payments (batch_id, txn_id, customer, merchant, category, amount, fraud, processed_at)\n"
                    "SELECT batch_id, txn_id, customer, merchant, category, amount, fraud, :ts\n"
                    "FROM raw_payments WHERE batch_id = :b;"
                )
                conn.execute(ins_stg_sql, {"ts": now_ts, "b": batch_id})
                sql_log.append(ins_stg_sql.replace(":b", str(batch_id)).replace(":ts", f"'{now_ts}'"))

            ins_mart_sql = (
                "INSERT INTO mart_merchant_summary\n"
                "(batch_id, merchant, category, txn_count, total_amount, null_amount_count, avg_amount, updated_at)\n"
                "SELECT batch_id, merchant, category, COUNT(*), COALESCE(SUM(amount), 0.0),\n"
                "       SUM(CASE WHEN amount IS NULL THEN 1 ELSE 0 END), AVG(amount), :ts\n"
                "FROM stg_payments WHERE batch_id = :b GROUP BY batch_id, merchant, category;"
            )
            conn.execute(ins_mart_sql, {"ts": now_ts, "b": batch_id})
            sql_log.append(ins_mart_sql.replace(":b", str(batch_id)).replace(":ts", f"'{now_ts}'"))

            if metric_name == "freshness_lag_sec":
                upd_runs_sql = (
                    "UPDATE pipeline_runs SET status = 'SUCCESS (SHADOW)', rows_out = :rows, error_message = NULL\n"
                    "WHERE batch_id = :b AND job_name IN ('stg_payments_transform', 'mart_merchant_summary_job');"
                )
                conn.execute(upd_runs_sql, {"rows": before["raw_unique_txns"], "b": batch_id})
                sql_log.append(
                    upd_runs_sql.replace(":b", str(batch_id)).replace(":rows", str(before["raw_unique_txns"]))
                )

            conn.commit()
            after = _capture_batch_stats(conn, batch_id)

        cloned_ok = shadow_db.exists()

    # Ephemeral temp directory is now deleted
    cleaned_up = not shadow_db.exists()
    hash_after = compute_file_sha256(DB_PATH)
    live_unchanged = hash_before == hash_after and hash_before != "MISSING"

    rev_diff = abs(after["mart_total_amount"] - after["expected_unique_amount"])

    checks = [
        DryRunCheckResult(
            check_name="Mart Row Count Matches Unique Raw Transactions",
            expected=f"{after['raw_unique_txns']} rows",
            observed=f"{after['mart_rows']} rows",
            passed=(after["mart_rows"] == after["raw_unique_txns"] and after["mart_rows"] > 0),
        ),
        DryRunCheckResult(
            check_name="Downstream Null Amount Rate < 1.0%",
            expected="< 1.0%",
            observed=f"{after['null_pct']:.2f}% ({after['mart_nulls']} nulls)",
            passed=(after["null_pct"] < 1.0),
        ),
        DryRunCheckResult(
            check_name="Staging Duplicate Rate Eliminated (0.0%)",
            expected="0.00%",
            observed=f"{after['dup_pct']:.2f}%",
            passed=(after["dup_pct"] == 0.0),
        ),
        DryRunCheckResult(
            check_name="Total Revenue Reconciles With Unique Raw Sum",
            expected=f"${after['expected_unique_amount']:,.2f} (±$0.01)",
            observed=f"${after['mart_total_amount']:,.2f} (diff ${rev_diff:.2f})",
            passed=(rev_diff <= 0.01),
        ),
        DryRunCheckResult(
            check_name="Live Production DB Unmodified (SHA-256 Match)",
            expected=f"{hash_before[:16]}...",
            observed=f"{hash_after[:16]}...",
            passed=live_unchanged,
        ),
    ]

    overall_passed = all(c.passed for c in checks) and cloned_ok and cleaned_up

    deltas = [
        DryRunMetricDelta(
            metric="Mart Rows (Batch)",
            before_value=f"{before['mart_rows']:,}",
            after_value=f"{after['mart_rows']:,}",
            delta=f"{after['mart_rows'] - before['mart_rows']:+,}",
            improved=(after["mart_rows"] == after["raw_unique_txns"]),
        ),
        DryRunMetricDelta(
            metric="Null Amount Rate",
            before_value=f"{before['null_pct']:.1f}% ({before['mart_nulls']})",
            after_value=f"{after['null_pct']:.1f}% ({after['mart_nulls']})",
            delta=f"{after['null_pct'] - before['null_pct']:+.1f}%",
            improved=(after["null_pct"] <= before["null_pct"]),
        ),
        DryRunMetricDelta(
            metric="Staging Duplicate Rate",
            before_value=f"{before['dup_pct']:.1f}%",
            after_value=f"{after['dup_pct']:.1f}%",
            delta=f"{after['dup_pct'] - before['dup_pct']:+.1f}%",
            improved=(after["dup_pct"] <= before["dup_pct"]),
        ),
        DryRunMetricDelta(
            metric="Mart Total Revenue",
            before_value=f"${before['mart_total_amount']:,.2f}",
            after_value=f"${after['mart_total_amount']:,.2f}",
            delta=_fmt_currency_delta(after["mart_total_amount"] - before["mart_total_amount"]),
            improved=(rev_diff <= 0.01),
        ),
    ]

    _record_audit(
        tool_name="shadow_snapshot_dryrun",
        target_system="ephemeral:shadow_platform.db (cloned via ?mode=ro)",
        query_or_params=f"batch_id={batch_id}, fault='{fault_class}', checks_passed={sum(c.passed for c in checks)}/{len(checks)}",
        status="ALLOWED",
        reason="OK (ephemeral clone destroyed; live DB hash unchanged)" if overall_passed else "DRYRUN_CHECK_FAILED",
        result_count=len(checks),
    )

    return DryRunReport(
        executed_at=now_ts,
        batch_id=batch_id,
        fault_class=fault_class,
        overall_passed=overall_passed,
        summary=(
            f"Shadow dry-run {'PASSED' if overall_passed else 'FAILED'} "
            f"({sum(c.passed for c in checks)}/{len(checks)} checks) on an isolated ephemeral clone. "
            "Temp sandbox destroyed; live platform.db SHA-256 verified unchanged."
        ),
        sql_executed_in_sandbox=sql_log,
        metric_deltas=deltas,
        validation_checks=checks,
        live_db_sha256_before=hash_before,
        live_db_sha256_after=hash_after,
        live_db_unchanged=live_unchanged,
        sandbox_cleaned_up=cleaned_up,
    )