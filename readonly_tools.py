from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from crewai.tools import tool
except ImportError:
    from crewai_tools import tool  # type: ignore

from core.platform_sim import DB_PATH, DEPLOYMENTS_PATH, LINEAGE_PATH, LIVE_DIR, LOGS_PATH

AUDIT_LOG_PATH = LIVE_DIR / "readonly_audit.jsonl"
APPROVAL_LOG_PATH = LIVE_DIR / "approval_decisions.jsonl"

FORBIDDEN_SQL_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|DETACH|VACUUM|REINDEX|PRAGMA|TRUNCATE|GRANT|REVOKE|MERGE|COMMIT|ROLLBACK)\b",
    re.IGNORECASE,
)

MONITORED_SURFACES: dict[str, Path] = {
    "sqlite:platform.db": DB_PATH,
    "file:lineage.json": LINEAGE_PATH,
    "file:etl_logs.jsonl": LOGS_PATH,
    "file:deployments.json": DEPLOYMENTS_PATH,
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Cryptographic Integrity Snapshots (Verifies Unchanged State Across Surfaces)
# ---------------------------------------------------------------------------

def compute_file_sha256(path: Path) -> str:
    if not path.exists():
        return "MISSING"
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def snapshot_platform_hashes() -> dict[str, str]:
    """Hashes every investigated surface (DB, lineage, logs, deployments) for integrity verification."""
    return {name: compute_file_sha256(path) for name, path in MONITORED_SURFACES.items()}


def compare_platform_snapshots(
    before: dict[str, str],
    after: dict[str, str],
) -> tuple[list[dict[str, Any]], bool]:
    checks: list[dict[str, Any]] = []
    all_unchanged = True
    for surface in MONITORED_SURFACES:
        h_before = before.get(surface, "MISSING")
        h_after = after.get(surface, "MISSING")
        unchanged = h_before == h_after and h_before != "MISSING"
        if not unchanged:
            all_unchanged = False
        checks.append(
            {
                "surface": surface,
                "sha256_before": h_before,
                "sha256_after": h_after,
                "unchanged": unchanged,
            }
        )
    return checks, all_unchanged


# ---------------------------------------------------------------------------
# Read-Only Audit Trail & Separate Human Governance Ledger
# ---------------------------------------------------------------------------

def _record_audit(
    tool_name: str,
    target_system: str,
    query_or_params: str,
    status: str,
    reason: str = "OK",
    result_count: int = 0,
) -> None:
    LIVE_DIR.mkdir(parents=True, exist_ok=True)
    entry = {
        "timestamp": _utc_now(),
        "tool_name": tool_name,
        "target_system": target_system,
        "access_mode": "READ_ONLY",
        "query_or_params": query_or_params[:300],
        "status": status,
        "reason": reason,
        "result_count": result_count,
    }
    with open(AUDIT_LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def clear_audit_log() -> None:
    if AUDIT_LOG_PATH.exists():
        AUDIT_LOG_PATH.unlink()


def get_audit_log() -> list[dict[str, Any]]:
    if not AUDIT_LOG_PATH.exists():
        return []
    records: list[dict[str, Any]] = []
    with open(AUDIT_LOG_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def record_approval_decision(
    package_id: str,
    signal_id: str,
    decision: str,
    reviewer_name: str,
    reviewer_role: str,
    reviewer_notes: str,
    db_sha256: str,
) -> dict[str, Any]:
    """
    Logs a human reviewer's governance decision ONLY into a separate ledger.
    Does not modify platform.db, pipelines, logs, or deployments.
    """
    LIVE_DIR.mkdir(parents=True, exist_ok=True)
    entry = {
        "decided_at": _utc_now(),
        "package_id": package_id,
        "signal_id": signal_id,
        "decision": decision,
        "reviewer_name": reviewer_name.strip() or "Anonymous Reviewer",
        "reviewer_role": reviewer_role.strip() or "Reviewer",
        "reviewer_notes": reviewer_notes.strip(),
        "changes_applied": False,
        "db_sha256_at_review": db_sha256[:16] + "...",
    }
    with open(APPROVAL_LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def get_approval_decisions() -> list[dict[str, Any]]:
    if not APPROVAL_LOG_PATH.exists():
        return []
    records: list[dict[str, Any]] = []
    with open(APPROVAL_LOG_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records[::-1]


# ---------------------------------------------------------------------------
# Layer 1 & Layer 2 Read-Only Enforcement
# ---------------------------------------------------------------------------

def validate_readonly_sql(sql: str) -> tuple[bool, str]:
    """Layer 1 Guard: Permits only a single read-only SELECT / WITH / EXPLAIN statement."""
    cleaned = sql.strip()
    if not cleaned:
        return False, "Empty SQL query rejected."

    if "--" in cleaned or "/*" in cleaned or "*/" in cleaned:
        return False, "SQL comments are disallowed in read-only mode."

    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()
    if ";" in cleaned:
        return False, "Multiple SQL statements are blocked in read-only mode."

    if not re.match(r"^(SELECT|WITH|EXPLAIN)\b", cleaned, re.IGNORECASE):
        return False, "Only SELECT, WITH, or EXPLAIN statements are allowed."

    match = FORBIDDEN_SQL_KEYWORDS.search(cleaned)
    if match:
        return False, f"Forbidden write/DDL keyword detected: '{match.group(0).upper()}'."

    if re.match(r"^(SELECT|WITH)\b", cleaned, re.IGNORECASE) and not re.search(
        r"\bLIMIT\s+\d+\b", cleaned, re.IGNORECASE
    ):
        cleaned = f"{cleaned} LIMIT 50"

    return True, cleaned


def _open_readonly_db() -> sqlite3.Connection:
    """Layer 2 Guard: Engine-level SQLite read-only URI + PRAGMA query_only."""
    if not DB_PATH.exists():
        raise FileNotFoundError("Platform database not initialized.")
    ro_uri = f"{DB_PATH.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(ro_uri, uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON;")
    return conn


# ---------------------------------------------------------------------------
# Underlying Python Functions (Callable by both CrewAI tools & UI)
# ---------------------------------------------------------------------------

def query_db_readonly_fn(sql: str) -> str:
    allowed, result_or_err = validate_readonly_sql(sql)
    if not allowed:
        _record_audit("query_db_readonly", "sqlite:platform.db", sql, "BLOCKED", result_or_err, 0)
        return json.dumps({"status": "BLOCKED", "reason": result_or_err})

    safe_sql = result_or_err
    try:
        with closing(_open_readonly_db()) as conn:
            cursor = conn.execute(safe_sql)
            rows = [dict(r) for r in cursor.fetchall()]
        _record_audit("query_db_readonly", "sqlite:platform.db", safe_sql, "ALLOWED", "OK", len(rows))
        return json.dumps({"status": "OK", "row_count": len(rows), "rows": rows}, default=str)
    except Exception as exc:
        _record_audit("query_db_readonly", "sqlite:platform.db", safe_sql, "ERROR", str(exc), 0)
        return json.dumps({"status": "ERROR", "reason": str(exc)})


def get_lineage_fn(table_or_job: str = "") -> str:
    if not LINEAGE_PATH.exists():
        return json.dumps({"status": "ERROR", "reason": "lineage.json not found."})
    data = json.loads(LINEAGE_PATH.read_text(encoding="utf-8"))
    query = table_or_job.strip().lower()
    if query:
        matched_nodes = [
            n for n in data.get("nodes", [])
            if query in n.get("id", "").lower() or query in str(n.get("job", "")).lower()
        ]
        result = {"filter": table_or_job, "matched_nodes": matched_nodes, "edges": data.get("edges", [])}
    else:
        result = data
    _record_audit(
        "get_lineage",
        "file:lineage.json",
        f"filter={table_or_job or 'ALL'}",
        "ALLOWED",
        "OK",
        len(data.get("nodes", [])),
    )
    return json.dumps(result)


def search_logs_readonly_fn(keyword: str = "", level: str = "", limit: int = 20) -> str:
    if not LOGS_PATH.exists():
        return json.dumps({"status": "ERROR", "reason": "etl_logs.jsonl not found."})

    kw = keyword.strip().lower()
    lvl = level.strip().upper()
    hits: list[dict[str, Any]] = []
    with open(LOGS_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            entry = json.loads(line)
            if lvl and entry.get("level", "").upper() != lvl:
                continue
            if kw and kw not in json.dumps(entry).lower():
                continue
            hits.append(entry)

    hits = hits[-max(1, min(limit, 50)):]
    _record_audit(
        "search_logs_readonly",
        "file:etl_logs.jsonl",
        f"keyword='{keyword}', level='{level}', limit={limit}",
        "ALLOWED",
        "OK",
        len(hits),
    )
    return json.dumps({"status": "OK", "hit_count": len(hits), "logs": hits})


def get_recent_deployments_fn(service: str = "", limit: int = 10) -> str:
    if not DEPLOYMENTS_PATH.exists():
        return json.dumps({"status": "ERROR", "reason": "deployments.json not found."})
    deployments = json.loads(DEPLOYMENTS_PATH.read_text(encoding="utf-8"))
    svc = service.strip().lower()
    if svc:
        deployments = [d for d in deployments if svc in d.get("service", "").lower()]
    deployments = deployments[-max(1, min(limit, 20)):]
    _record_audit(
        "get_recent_deployments",
        "file:deployments.json",
        f"service='{service or 'ALL'}', limit={limit}",
        "ALLOWED",
        "OK",
        len(deployments),
    )
    return json.dumps({"status": "OK", "count": len(deployments), "deployments": deployments})


def run_write_block_self_test() -> dict[str, Any]:
    """Tests Layer 1 (SQL Guard) & Layer 2 (SQLite mode=ro) plus SHA-256 unchanged proof."""
    malicious_sql = "DELETE FROM raw_payments WHERE batch_id = 1;"
    hash_before = compute_file_sha256(DB_PATH)
    layer1_result = json.loads(query_db_readonly_fn(malicious_sql))

    try:
        with closing(_open_readonly_db()) as conn:
            conn.execute(malicious_sql)
        layer2_blocked = False
        layer2_msg = "UNEXPECTED: write succeeded"
    except sqlite3.OperationalError as exc:
        layer2_blocked = True
        layer2_msg = str(exc)
        _record_audit(
            "engine_ro_selftest",
            "sqlite:platform.db",
            malicious_sql,
            "BLOCKED",
            f"SQLite Engine: {layer2_msg}",
            0,
        )

    hash_after = compute_file_sha256(DB_PATH)
    return {
        "attempted_sql": malicious_sql,
        "layer1_sql_guard_blocked": layer1_result.get("status") == "BLOCKED",
        "layer1_message": layer1_result.get("reason", ""),
        "layer2_db_engine_blocked": layer2_blocked,
        "layer2_message": layer2_msg,
        "db_sha256_before": hash_before,
        "db_sha256_after": hash_after,
        "db_unchanged": hash_before == hash_after and hash_before != "MISSING",
    }


# ---------------------------------------------------------------------------
# CrewAI Read-Only Tool Wrappers (No Write Tools Defined)
# ---------------------------------------------------------------------------

@tool("query_db_readonly")
def query_db_readonly(sql: str) -> str:
    """
    Execute a strictly READ-ONLY SQLite SELECT query against platform.db.
    Available tables: raw_payments, stg_payments, mart_merchant_summary, pipeline_runs.
    Only SELECT/WITH/EXPLAIN queries are permitted; writes are blocked and audited.
    """
    return query_db_readonly_fn(sql)


@tool("get_lineage")
def get_lineage(table_or_job: str = "") -> str:
    """
    Read the data pipeline lineage graph (upstream/downstream tables, jobs, owners, SLAs).
    Pass an optional table or job name to filter, or leave empty for the full graph.
    """
    return get_lineage_fn(table_or_job)


@tool("search_logs_readonly")
def search_logs_readonly(keyword: str = "", level: str = "", limit: int = 20) -> str:
    """
    Search structured pipeline logs (etl_logs.jsonl) in read-only mode.
    Filter optionally by keyword (e.g., 'Schema', 'retry', 'ConnectionPool', batch number)
    and/or level ('INFO', 'WARN', 'ERROR').
    """
    return search_logs_readonly_fn(keyword=keyword, level=level, limit=limit)


@tool("get_recent_deployments")
def get_recent_deployments(service: str = "", limit: int = 10) -> str:
    """
    Inspect recent service deployments, commit diffs, and config changes (deployments.json)
    in read-only mode. Filter optionally by service name.
    """
    return get_recent_deployments_fn(service=service, limit=limit)


READONLY_TOOLS = [
    query_db_readonly,
    get_lineage,
    search_logs_readonly,
    get_recent_deployments,
]
