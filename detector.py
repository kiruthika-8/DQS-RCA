from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import polars as pl

from core.platform_sim import DB_PATH, STATE_PATH, init_platform
from core.readonly_tools import _open_readonly_db
from core.schemas import AbnormalSignal


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def observe_platform() -> tuple[list[AbnormalSignal], pl.DataFrame, dict[str, Any]]:
    """
    Strictly read-only Polars observer.
    Compares the latest batch against historical rolling baselines and emits typed AbnormalSignals.
    """
    if not DB_PATH.exists() or not STATE_PATH.exists():
        init_platform(reset=True)

    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    latest_batch = int(state.get("current_batch_id", 0))
    mart_lag_sec = int(state.get("mart_simulated_lag_sec", 0))

    with _open_readonly_db() as conn:
        raw_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT
                    batch_id,
                    COUNT(*) AS raw_row_count,
                    COUNT(DISTINCT txn_id) AS raw_unique_txns
                FROM raw_payments
                GROUP BY batch_id
                ORDER BY batch_id
                """
            ).fetchall()
        ]
        mart_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT
                    batch_id,
                    SUM(txn_count) AS mart_txn_count,
                    SUM(total_amount) AS mart_total_amount,
                    SUM(null_amount_count) AS mart_null_count,
                    MAX(updated_at) AS mart_updated_at
                FROM mart_merchant_summary
                GROUP BY batch_id
                ORDER BY batch_id
                """
            ).fetchall()
        ]
        latest_runs = [
            dict(r)
            for r in conn.execute(
                """
                SELECT job_name, status, rows_in, rows_out, duration_ms, error_message
                FROM pipeline_runs
                WHERE batch_id = ?
                ORDER BY run_id
                """,
                (latest_batch,),
            ).fetchall()
        ]

    raw_df = pl.DataFrame(raw_rows) if raw_rows else pl.DataFrame(
        schema={"batch_id": pl.Int64, "raw_row_count": pl.Int64, "raw_unique_txns": pl.Int64}
    )
    mart_df = pl.DataFrame(mart_rows) if mart_rows else pl.DataFrame(
        schema={
            "batch_id": pl.Int64,
            "mart_txn_count": pl.Int64,
            "mart_total_amount": pl.Float64,
            "mart_null_count": pl.Int64,
            "mart_updated_at": pl.Utf8,
        }
    )

    metrics_df = (
        raw_df.join(mart_df, on="batch_id", how="left")
        .with_columns(
            [
                (
                    (pl.col("raw_row_count") - pl.col("raw_unique_txns"))
                    / pl.col("raw_row_count").clip(lower_bound=1)
                    * 100.0
                )
                .round(2)
                .alias("duplicate_pct"),
                (
                    pl.col("mart_null_count").fill_null(0)
                    / pl.col("mart_txn_count").fill_null(1).clip(lower_bound=1)
                    * 100.0
                )
                .round(2)
                .alias("null_amount_pct"),
                pl.col("mart_txn_count").fill_null(0).alias("mart_txn_count"),
                pl.col("mart_total_amount").fill_null(0.0).round(2).alias("mart_total_amount"),
            ]
        )
        .sort("batch_id")
    )

    signals: list[AbnormalSignal] = []
    if metrics_df.height == 0:
        return signals, metrics_df, {"latest_batch": 0, "status": "EMPTY", "latest_runs": []}

    latest_row = metrics_df.filter(pl.col("batch_id") == latest_batch).to_dicts()[0]
    baseline_df = metrics_df.filter(pl.col("batch_id") < latest_batch)

    baseline_txns = float(baseline_df["mart_txn_count"].mean() or 120.0) if baseline_df.height > 0 else 120.0
    baseline_null_pct = float(baseline_df["null_amount_pct"].mean() or 0.0) if baseline_df.height > 0 else 0.0
    baseline_dup_pct = float(baseline_df["duplicate_pct"].mean() or 0.0) if baseline_df.height > 0 else 0.0
    now_ts = _utc_now()

    # Signal 1: Freshness SLA breach / missing downstream mart batch
    if mart_lag_sec > 300 or latest_row["mart_txn_count"] == 0:
        signals.append(
            AbnormalSignal(
                signal_id=f"SIG-B{latest_batch}-FRESHNESS",
                detected_at=now_ts,
                batch_id=latest_batch,
                table_name="mart_merchant_summary",
                metric_name="freshness_lag_sec",
                expected_range="0s - 300s (SLA)",
                observed_value=f"{mart_lag_sec}s (0 mart rows for batch {latest_batch})",
                severity="critical",
                summary=(
                    f"mart_merchant_summary breached its 300s freshness SLA (lag={mart_lag_sec}s) "
                    f"and produced 0 rows for batch {latest_batch} despite {latest_row['raw_row_count']} raw rows arriving."
                ),
            )
        )

    # Signal 2: Null amount spike in downstream mart
    if latest_row["null_amount_pct"] >= 5.0 and latest_row["mart_txn_count"] > 0:
        signals.append(
            AbnormalSignal(
                signal_id=f"SIG-B{latest_batch}-NULLSPIKE",
                detected_at=now_ts,
                batch_id=latest_batch,
                table_name="mart_merchant_summary",
                metric_name="null_amount_pct",
                expected_range=f"{baseline_null_pct:.1f}% - 2.0%",
                observed_value=f"{latest_row['null_amount_pct']:.1f}%",
                severity="critical",
                summary=(
                    f"Null amount rate in mart_merchant_summary jumped to {latest_row['null_amount_pct']:.1f}% "
                    f"on batch {latest_batch} (baseline: {baseline_null_pct:.1f}%), collapsing reported total_amount."
                ),
            )
        )

    # Signal 3: Duplicate storm / unexpected volume inflation
    if latest_row["duplicate_pct"] >= 5.0 or (
        latest_row["mart_txn_count"] > baseline_txns * 1.30 and baseline_txns > 0
    ):
        signals.append(
            AbnormalSignal(
                signal_id=f"SIG-B{latest_batch}-DUPSTORM",
                detected_at=now_ts,
                batch_id=latest_batch,
                table_name="mart_merchant_summary",
                metric_name="volume_and_duplicate_pct",
                expected_range=f"~{baseline_txns:.0f} txns/batch, {baseline_dup_pct:.1f}% dupes",
                observed_value=f"{latest_row['mart_txn_count']} txns ({latest_row['duplicate_pct']:.1f}% duplicate txn_ids)",
                severity="critical",
                summary=(
                    f"mart_merchant_summary transaction volume spiked to {latest_row['mart_txn_count']} "
                    f"(vs baseline {baseline_txns:.0f}) with {latest_row['duplicate_pct']:.1f}% duplicate txn_ids in batch {latest_batch}."
                ),
            )
        )

    platform_summary = {
        "latest_batch": latest_batch,
        "status": "ANOMALY DETECTED" if signals else "HEALTHY",
        "mart_lag_sec": mart_lag_sec,
        "latest_mart_txns": int(latest_row["mart_txn_count"]),
        "latest_null_pct": float(latest_row["null_amount_pct"]),
        "latest_dup_pct": float(latest_row["duplicate_pct"]),
        "latest_total_amount": float(latest_row["mart_total_amount"]),
        "latest_runs": latest_runs,
    }
    return signals, metrics_df, platform_summary