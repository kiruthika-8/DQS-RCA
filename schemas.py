from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Legacy DQS-AI Static Audit Contracts (Preserved for compatibility)
# ---------------------------------------------------------------------------

class DatasetInfo(BaseModel):
    dataset_name: str
    total_rows: int
    columns: list[str]


class QualityResult(BaseModel):
    dataset_name: str
    overall_score: float
    dimension_scores: dict[str, float]
    recommendations: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Level 01: Observe, Detect & Read-Only Root Cause Diagnosis Contracts
# ---------------------------------------------------------------------------

class AbnormalSignal(BaseModel):
    signal_id: str
    detected_at: str
    batch_id: int
    table_name: str
    metric_name: str
    expected_range: str
    observed_value: str
    severity: Literal["warning", "critical"]
    summary: str


class EvidenceItem(BaseModel):
    source: Literal["database", "logs", "lineage", "deployments"]
    timestamp: str = Field(default="N/A")
    tool_call: str = Field(description="Exact read-only query, log filter, or lookup executed")
    raw_excerpt: str = Field(description="Verbatim data, log line, or diff snippet proving the finding")


class DiagnosisReport(BaseModel):
    signal_id: str
    what_went_wrong: str = Field(description="Clear statement of the failure mode and symptom")
    where: str = Field(description="Exact upstream service, job, or table where the root cause originated")
    why: str = Field(description="Step-by-step causal chain from root cause to downstream signal")
    confidence_score: float = Field(ge=0.0, le=1.0)
    confidence_level: Literal["High", "Medium", "Low"]
    confidence_rationale: str = Field(description="Justification tied to verified corroborating sources")
    supporting_evidence: list[EvidenceItem] = Field(default_factory=list)
    ruled_out_hypotheses: list[str] = Field(default_factory=list)
    verified_sources: list[str] = Field(default_factory=list)
    read_only_verified: bool = Field(default=True)
    tool_calls_executed: int = Field(default=0)


# ---------------------------------------------------------------------------
# Level 02: Remediation Recommendation & Shadow Dry-Run Contracts
# ---------------------------------------------------------------------------

class RiskItem(BaseModel):
    risk: str = Field(description="Specific technical or operational risk of applying the proposed fix")
    severity: Literal["Low", "Medium", "High"]
    mitigation: str = Field(description="Concrete step engineers should take to reduce this risk")


class ImpactAssessment(BaseModel):
    affected_systems: list[str] = Field(default_factory=list, description="Tables, jobs, APIs, and dashboards affected")
    estimated_downtime: str = Field(description="Expected service interruption or processing window")
    data_backfill_scope: str = Field(description="Exact batches, time windows, or row counts needing replay")
    business_impact: str = Field(description="Effect on revenue metrics, SLAs, or downstream stakeholders")


class ValidationPlan(BaseModel):
    pre_change_checks: list[str] = Field(default_factory=list, description="Read-only readiness checks before rollout")
    post_change_checks: list[str] = Field(default_factory=list, description="SELECT queries or metrics verifying fix")
    success_criteria: str = Field(description="Measurable pass condition required before closing the incident")


class RollbackPlan(BaseModel):
    rollback_triggers: list[str] = Field(default_factory=list, description="Metrics or errors triggering immediate revert")
    rollback_steps: list[str] = Field(default_factory=list, description="Ordered steps to restore the known-good state")
    data_recovery_notes: str = Field(description="How to handle partial or reprocessed batches during rollback")
    estimated_rollback_time: str = Field(description="Expected duration to complete rollback")


class RemediationRecommendation(BaseModel):
    summary: str = Field(description="Concise summary of the recommended remediation")
    target_component: str = Field(description="Exact service, transform, or config to be changed by a human")
    proposed_steps: list[str] = Field(default_factory=list, description="Ordered human-executable fix steps")
    proposed_patch_preview: str = Field(description="Proposed SQL/config/code diff (PROPOSAL ONLY — NOT APPLIED)")
    risks: list[RiskItem] = Field(default_factory=list)
    impact: ImpactAssessment
    validation_approach: ValidationPlan
    rollback_considerations: RollbackPlan
    fallback_template_used: bool = Field(default=False)


class DryRunMetricDelta(BaseModel):
    metric: str
    before_value: str
    after_value: str
    delta: str
    improved: bool


class DryRunCheckResult(BaseModel):
    check_name: str
    expected: str
    observed: str
    passed: bool


class DryRunReport(BaseModel):
    sandbox_mode: str = "EPHEMERAL_SQLITE_CLONE"
    executed_at: str
    batch_id: int
    fault_class: str
    overall_passed: bool
    summary: str
    sql_executed_in_sandbox: list[str] = Field(default_factory=list)
    metric_deltas: list[DryRunMetricDelta] = Field(default_factory=list)
    validation_checks: list[DryRunCheckResult] = Field(default_factory=list)
    live_db_sha256_before: str
    live_db_sha256_after: str
    live_db_unchanged: bool
    sandbox_cleaned_up: bool = True


# ---------------------------------------------------------------------------
# Human Approval Gate & Zero-Mutation Cryptographic Integrity Contracts
# ---------------------------------------------------------------------------

class IntegrityCheckItem(BaseModel):
    surface: str
    sha256_before: str
    sha256_after: str
    unchanged: bool


class ApprovalPackage(BaseModel):
    package_id: str
    created_at: str
    status: Literal[
        "AWAITING_HUMAN_APPROVAL",
        "APPROVED_FOR_MANUAL_EXECUTION",
        "CHANGES_REQUESTED",
        "REJECTED",
    ] = "AWAITING_HUMAN_APPROVAL"
    changes_applied: bool = Field(default=False, description="Hard invariant: agent applies no changes")
    stopped_at_human_gate: bool = Field(default=True, description="Hard invariant: workflow stops at human gate")
    integrity_checks: list[IntegrityCheckItem] = Field(default_factory=list)
    integrity_verified: bool = Field(default=False)
    db_sha256_before: str
    db_sha256_after: str
    signal: AbnormalSignal
    diagnosis: DiagnosisReport
    remediation: RemediationRecommendation
    dry_run: DryRunReport | None = None
    read_only_audit_count: int = Field(default=0)
    read_only_blocked_count: int = Field(default=0)
    reviewer_name: str | None = None
    reviewer_role: str | None = None
    reviewer_notes: str | None = None
    decided_at: str | None = None
