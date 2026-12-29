from __future__ import annotations

import csv
import json
import random
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

LIVE_DIR = Path("data/live_platform")
DB_PATH = LIVE_DIR / "platform.db"
LINEAGE_PATH = LIVE_DIR / "lineage.json"
LOGS_PATH = LIVE_DIR / "etl_logs.jsonl"
DEPLOYMENTS_PATH = LIVE_DIR / "deployments.json"
STATE_PATH = LIVE_DIR / "platform_state.json"

DEFAULT_SEED_CSV = Path("data/bs140513_032310.csv")

LINEAGE_GRAPH: dict[str, Any] = {
    "nodes": [
        {
            "id": "payment_gateway_api",
            "type": "upstream_source",
            "owner": "checkout-platform",
            "sla_freshness_sec": 60,
            "downstream": ["raw_payments"],
        },
        {
            "id": "raw_payments",
            "type": "table",
            "job": "payment_ingest_service",
            "owner": "data-ingestion",
            "upstream": ["payment_gateway_api"],
            "downstream": ["stg_payments"],
        },
        {
            "id": "stg_payments",
            "type": "table",
            "job": "stg_payments_transform",
            "owner": "analytics-eng",
            "upstream": ["raw_payments"],
            "downstream": ["mart_merchant_summary"],
        },
        {
            "id": "mart_merchant_summary",
            "type": "table",
            "job": "mart_merchant_summary_job",
            "owner": "finops-bi",
            "sla_freshness_sec": 300,
            "upstream": ["stg_payments"],
            "downstream": ["executive_revenue_dashboard"],
        },
    ],
    "edges": [
        {"from": "payment_gateway_api", "to": "raw_payments", "job": "payment_ingest_service"},
        {"from": "raw_payments", "to": "stg_payments", "job": "stg_payments_transform"},
        {"from": "stg_payments", "to": "mart_merchant_summary", "job": "mart_merchant_summary_job"},
    ],
}

SAMPLE_MERCHANTS = ["M348934600", "M1823072687", "M1053599405", "M85975013", "M1198415165"]
SAMPLE_CATEGORIES = [
    "es_transportation",
    "es_health",
    "es_food",
    "es_fashion",
    "es_tech",
]


def _utc_now(offset_seconds: int = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=offset_seconds)).isoformat(timespec="seconds")


def _append_log(service: str, job: str, level: str, batch_id: int, message: str, details: dict[str, Any] | None = None) -> None:
    entry = {
        "timestamp": _utc_now(),
        "service": service,
        "job": job,
        "level": level,
        "batch_id": batch_id,
        "message": message,
        "details": details or {},
    }
    with open(LOGS_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def _append_deployment(deploy: dict[str, Any]) -> None:
    deployments = []
    if DEPLOYMENTS_PATH.exists():
        deployments = json.loads(DEPLOYMENTS_PATH.read_text(encoding="utf-8"))
    deployments.append(deploy)
    DEPLOYMENTS_PATH.write_text(json.dumps(deployments, indent=2), encoding="utf-8")


def _load_seed_pool(max_rows: int = 1200) -> list[dict[str, Any]]:
    """Loads sample rows from BankSim CSV if available; otherwise generates realistic rows."""
    pool: list[dict[str, Any]] = []
    if DEFAULT_SEED_CSV.exists():
        try:
            with open(DEFAULT_SEED_CSV, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for idx, row in enumerate(reader):
                    if idx >= max_rows:
                        break
                    pool.append(
                        {
                            "step": int(row.get("step", 0)),
                            "customer": str(row.get("customer", "")).strip("'"),
                            "merchant": str(row.get("merchant", "")).strip("'"),
                            "category": str(row.get("category", "")).strip("'"),
                            "amount": float(row.get("amount", 0.0)),
                            "fraud": int(row.get("fraud", 0)),
                        }
                    )
        except Exception:
            pool = []

    if not pool:
        rng = random.Random(42)
        for i in range(max_rows):
            pool.append(
                {
                    "step": i % 180,
                    "customer": f"C{1000000000 + rng.randint(1, 50000)}",
                    "merchant": rng.choice(SAMPLE_MERCHANTS),
                    "category": rng.choice(SAMPLE_CATEGORIES),
                    "amount": round(rng.uniform(5.0, 250.0), 2),
                    "fraud": 1 if rng.random() < 0.015 else 0,
                }
            )
    return pool


_SEED_POOL_CACHE: list[dict[str, Any]] | None = None


def _get_seed_pool() -> list[dict[str, Any]]:
    global _SEED_POOL_CACHE
    if _SEED_POOL_CACHE is None:
        _SEED_POOL_CACHE = _load_seed_pool()
    return _SEED_POOL_CACHE


def _create_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS raw_payments (
            batch_id INTEGER NOT NULL,
            txn_id TEXT NOT NULL,
            step INTEGER,
            customer TEXT,
            merchant TEXT,
            category TEXT,
            amount REAL,
            fraud INTEGER,
            raw_payload_schema TEXT,
            ingested_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS stg_payments (
            batch_id INTEGER NOT NULL,
            txn_id TEXT NOT NULL,
            customer TEXT,
            merchant TEXT,
            category TEXT,
            amount REAL,
            fraud INTEGER,
            processed_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS mart_merchant_summary (
            batch_id INTEGER NOT NULL,
            merchant TEXT NOT NULL,
            category TEXT NOT NULL,
            txn_count INTEGER NOT NULL,
            total_amount REAL NOT NULL,
            null_amount_count INTEGER NOT NULL,
            avg_amount REAL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS pipeline_runs (
            run_id TEXT PRIMARY KEY,
            batch_id INTEGER NOT NULL,
            job_name TEXT NOT NULL,
            status TEXT NOT NULL,
            rows_in INTEGER NOT NULL,
            rows_out INTEGER NOT NULL,
            duration_ms INTEGER NOT NULL,
            started_at TEXT NOT NULL,
            error_message TEXT
        );
        """
    )


def init_platform(reset: bool = False) -> dict[str, Any]:
    """Initializes the live platform directory, DB, lineage, logs, and 5 healthy baseline batches."""
    LIVE_DIR.mkdir(parents=True, exist_ok=True)

    if not reset and DB_PATH.exists() and STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))

    for path in (DB_PATH, LOGS_PATH, DEPLOYMENTS_PATH, STATE_PATH):
        if path.exists():
            path.unlink()

    LINEAGE_PATH.write_text(json.dumps(LINEAGE_GRAPH, indent=2), encoding="utf-8")

    baseline_deployments = [
        {
            "deploy_id": "DEP-400",
            "timestamp": _utc_now(-7200),
            "service": "payment_ingest_service",
            "author": "ci-bot",
            "commit_sha": "a1b2c3d",
            "summary": "Routine dependency patch; idempotency checks enabled",
            "diff": "idempotency_key_check: true (unchanged)",
        },
        {
            "deploy_id": "DEP-401",
            "timestamp": _utc_now(-3600),
            "service": "stg_payments_transform",
            "author": "analytics-eng",
            "commit_sha": "e4f5a6b",
            "summary": "Standardized category trim logic in staging SQL",
            "diff": "+ TRIM(category) AS category",
        },
    ]
    DEPLOYMENTS_PATH.write_text(json.dumps(baseline_deployments, indent=2), encoding="utf-8")

    with sqlite3.connect(DB_PATH) as conn:
        _create_tables(conn)

    state = {
        "current_batch_id": 0,
        "last_fault_mode": "healthy",
        "last_run_at": _utc_now(),
        "mart_simulated_lag_sec": 12,
    }
    STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")

    # Seed 5 healthy baseline batches so anomaly detection has a stable rolling baseline
    for _ in range(5):
        state = run_next_batch(fault="healthy")

    return state


def run_next_batch(fault: str = "healthy", batch_size: int = 120) -> dict[str, Any]:
    """
    Runs one micro-batch across raw -> stg -> mart.
    Supported faults:
      - 'healthy'
      - 'duplicate_storm'
      - 'schema_drift_nulls'
      - 'etl_crash_stale'
    """
    if not DB_PATH.exists() or not STATE_PATH.exists():
        init_platform(reset=True)

    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    batch_id = int(state["current_batch_id"]) + 1
    now_ts = _utc_now()
    pool = _get_seed_pool()
    rng = random.Random(batch_id * 97 + hash(fault) % 1000)
    sampled = [rng.choice(pool) for _ in range(batch_size)]

    raw_rows: list[tuple[Any, ...]] = []
    stg_rows: list[tuple[Any, ...]] = []
    payload_schema = "v2.3 (amount)"

    # 1) Build RAW batch + inject upstream fault context
    if fault == "duplicate_storm":
        _append_deployment(
            {
                "deploy_id": f"DEP-402-B{batch_id}",
                "timestamp": _utc_now(-90),
                "service": "payment_ingest_service",
                "author": "ops-hotfix",
                "commit_sha": "9f8e7d6",
                "summary": "Increased Kafka consumer retry count and disabled idempotency dedup cache to reduce latency",
                "diff": "- idempotency_key_check: true\n+ idempotency_key_check: false\n+ max_retries: 5",
            }
        )
        for i, r in enumerate(sampled):
            txn_id = f"TXN-{batch_id:04d}-{i:04d}"
            row = (batch_id, txn_id, r["step"], r["customer"], r["merchant"], r["category"], r["amount"], r["fraud"], payload_schema, now_ts)
            raw_rows.append(row)
            # Duplicate 45% of transactions due to retry storm
            if i % 2 == 0:
                raw_rows.append(row)
        _append_log(
            service="payment_ingest_service",
            job="payment_ingest_service",
            level="WARN",
            batch_id=batch_id,
            message="Consumer rebalance retry storm detected; duplicate txn_ids emitted because idempotency_key_check=false",
            details={"emitted_rows": len(raw_rows), "unique_txns": len(sampled), "config_ref": f"DEP-402-B{batch_id}"},
        )

    elif fault == "schema_drift_nulls":
        payload_schema = "v2.4 (txn_amount)"
        _append_deployment(
            {
                "deploy_id": f"DEP-403-B{batch_id}",
                "timestamp": _utc_now(-120),
                "service": "payment_gateway_api",
                "author": "checkout-team",
                "commit_sha": "7c6b5a4",
                "summary": "Renamed JSON payload field 'amount' to 'txn_amount' in gateway v2.4 response",
                "diff": "- \"amount\": decimal\n+ \"txn_amount\": decimal",
            }
        )
        for i, r in enumerate(sampled):
            txn_id = f"TXN-{batch_id:04d}-{i:04d}"
            raw_rows.append(
                (batch_id, txn_id, r["step"], r["customer"], r["merchant"], r["category"], r["amount"], r["fraud"], payload_schema, now_ts)
            )
        _append_log(
            service="payment_ingest_service",
            job="payment_ingest_service",
            level="INFO",
            batch_id=batch_id,
            message="Ingested batch with upstream gateway schema v2.4 (field renamed to txn_amount)",
            details={"rows": len(raw_rows), "payload_schema": payload_schema},
        )

    else:
        # healthy or etl_crash_stale (raw ingest succeeds in both)
        for i, r in enumerate(sampled):
            txn_id = f"TXN-{batch_id:04d}-{i:04d}"
            raw_rows.append(
                (batch_id, txn_id, r["step"], r["customer"], r["merchant"], r["category"], r["amount"], r["fraud"], payload_schema, now_ts)
            )
        _append_log(
            service="payment_ingest_service",
            job="payment_ingest_service",
            level="INFO",
            batch_id=batch_id,
            message="Batch ingested cleanly into raw_payments",
            details={"rows": len(raw_rows), "payload_schema": payload_schema},
        )

    # 2) Write RAW + run STG and MART stages
    with sqlite3.connect(DB_PATH) as conn:
        _create_tables(conn)
        conn.executemany(
            """
            INSERT INTO raw_payments
            (batch_id, txn_id, step, customer, merchant, category, amount, fraud, raw_payload_schema, ingested_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            raw_rows,
        )
        conn.execute(
            """
            INSERT INTO pipeline_runs (run_id, batch_id, job_name, status, rows_in, rows_out, duration_ms, started_at, error_message)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (f"RUN-{batch_id}-RAW", batch_id, "payment_ingest_service", "SUCCESS", len(sampled), len(raw_rows), rng.randint(110, 210), now_ts, None),
        )

        # Case A: ETL Crash -> STG fails, MART is skipped and becomes stale
        if fault == "etl_crash_stale":
            _append_deployment(
                {
                    "deploy_id": f"DEP-404-B{batch_id}",
                    "timestamp": _utc_now(-150),
                    "service": "stg_payments_transform",
                    "author": "infra-tuning",
                    "commit_sha": "3d2e1f0",
                    "summary": "Reduced DB connection pool max_connections from 20 to 1 and query_timeout_ms to 50",
                    "diff": "- max_connections: 20\n+ max_connections: 1\n- query_timeout_ms: 5000\n+ query_timeout_ms: 50",
                }
            )
            err_msg = "ConnectionPoolExhaustedError: Unable to acquire DB connection within 50ms (max_connections=1)"
            conn.execute(
                """
                INSERT INTO pipeline_runs (run_id, batch_id, job_name, status, rows_in, rows_out, duration_ms, started_at, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (f"RUN-{batch_id}-STG", batch_id, "stg_payments_transform", "FAILED", len(raw_rows), 0, 52, now_ts, err_msg),
            )
            conn.execute(
                """
                INSERT INTO pipeline_runs (run_id, batch_id, job_name, status, rows_in, rows_out, duration_ms, started_at, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (f"RUN-{batch_id}-MART", batch_id, "mart_merchant_summary_job", "SKIPPED", 0, 0, 0, now_ts, "Upstream dependency stg_payments_transform failed"),
            )
            # Backdate latest mart updated_at so freshness SLA breach is immediately observable
            stale_ts = _utc_now(-1920)
            conn.execute("UPDATE mart_merchant_summary SET updated_at = ? WHERE batch_id = ?", (stale_ts, batch_id - 1))

            _append_log(
                service="stg_payments_transform",
                job="stg_payments_transform",
                level="ERROR",
                batch_id=batch_id,
                message=err_msg,
                details={"deploy_ref": f"DEP-404-B{batch_id}", "upstream_batch_ready": True},
            )
            _append_log(
                service="mart_merchant_summary_job",
                job="mart_merchant_summary_job",
                level="WARN",
                batch_id=batch_id,
                message="Skipped mart refresh because upstream stg_payments_transform failed; SLA freshness breached (>300s)",
                details={"last_successful_batch": batch_id - 1, "freshness_lag_sec": 1920},
            )
            mart_lag_sec = 1920

        else:
            # Build STG rows
            for idx, r in enumerate(raw_rows):
                amt = r[6]
                if fault == "schema_drift_nulls" and idx % 10 != 0:
                    # 90% of rows fail to map 'amount' because gateway renamed it to 'txn_amount'
                    amt = None
                stg_rows.append((r[0], r[1], r[3], r[4], r[5], amt, r[7], now_ts))

            conn.executemany(
                """
                INSERT INTO stg_payments (batch_id, txn_id, customer, merchant, category, amount, fraud, processed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                stg_rows,
            )
            conn.execute(
                """
                INSERT INTO pipeline_runs (run_id, batch_id, job_name, status, rows_in, rows_out, duration_ms, started_at, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (f"RUN-{batch_id}-STG", batch_id, "stg_payments_transform", "SUCCESS", len(raw_rows), len(stg_rows), rng.randint(150, 280), now_ts, None),
            )

            if fault == "schema_drift_nulls":
                null_cnt = sum(1 for row in stg_rows if row[5] is None)
                _append_log(
                    service="stg_payments_transform",
                    job="stg_payments_transform",
                    level="WARN",
                    batch_id=batch_id,
                    message="SchemaMismatchWarning: Expected column 'amount' missing in v2.4 payload (found 'txn_amount'); coerced to NULL",
                    details={"null_amount_rows": null_cnt, "total_rows": len(stg_rows), "upstream_schema": payload_schema},
                )
            else:
                _append_log(
                    service="stg_payments_transform",
                    job="stg_payments_transform",
                    level="INFO",
                    batch_id=batch_id,
                    message="Transformed raw_payments into stg_payments successfully",
                    details={"rows_out": len(stg_rows)},
                )

            # Aggregate STG -> MART
            conn.execute(
                """
                INSERT INTO mart_merchant_summary
                (batch_id, merchant, category, txn_count, total_amount, null_amount_count, avg_amount, updated_at)
                SELECT
                    batch_id,
                    merchant,
                    category,
                    COUNT(*) AS txn_count,
                    COALESCE(SUM(amount), 0.0) AS total_amount,
                    SUM(CASE WHEN amount IS NULL THEN 1 ELSE 0 END) AS null_amount_count,
                    AVG(amount) AS avg_amount,
                    ? AS updated_at
                FROM stg_payments
                WHERE batch_id = ?
                GROUP BY batch_id, merchant, category
                """,
                (now_ts, batch_id),
            )
            mart_count = conn.execute(
                "SELECT COUNT(*) FROM mart_merchant_summary WHERE batch_id = ?", (batch_id,)
            ).fetchone()[0]
            conn.execute(
                """
                INSERT INTO pipeline_runs (run_id, batch_id, job_name, status, rows_in, rows_out, duration_ms, started_at, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (f"RUN-{batch_id}-MART", batch_id, "mart_merchant_summary_job", "SUCCESS", len(stg_rows), mart_count, rng.randint(90, 170), now_ts, None),
            )
            _append_log(
                service="mart_merchant_summary_job",
                job="mart_merchant_summary_job",
                level="INFO",
                batch_id=batch_id,
                message="Updated mart_merchant_summary for batch",
                details={"merchant_groups": mart_count},
            )
            mart_lag_sec = 8

        conn.commit()

    new_state = {
        "current_batch_id": batch_id,
        "last_fault_mode": fault,
        "last_run_at": now_ts,
        "mart_simulated_lag_sec": mart_lag_sec,
    }
    STATE_PATH.write_text(json.dumps(new_state, indent=2), encoding="utf-8")
    return new_state
