from pydantic import BaseModel, Field
from typing import Dict, List ,Literal


class DatasetInfo(BaseModel):

    dataset_name: str

    total_rows: int = Field(ge=1)

    columns: List[str]


class QualityResult(BaseModel):

    dataset_name: str

    overall_score: float = Field(
        ge=0,
        le=100
    )

    dimension_scores: Dict[str, float]

    recommendations: List[str] = []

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
    timestamp: str = Field(default="unknown")
    tool_call: str = Field(description="Exact read-only query, log filter, or lookup executed")
    raw_excerpt: str = Field(description="Verbatim data, log line, or diff snippet proving the finding")


class DiagnosisReport(BaseModel):
    signal_id: str
    what_went_wrong: str = Field(description="Clear statement of the failure mode and symptom")
    where: str = Field(description="Exact upstream service, job, or table where the root cause originated")
    why: str = Field(description="Step-by-step causal chain from root cause to downstream signal")
    confidence_score: float = Field(ge=0.0, le=1.0)
    confidence_level: Literal["High", "Medium", "Low"]
    confidence_rationale: str = Field(description="Justification tied to corroborating read-only evidence sources")
    supporting_evidence: list[EvidenceItem] = Field(default_factory=list)
    ruled_out_hypotheses: list[str] = Field(default_factory=list)
    read_only_verified: bool = Field(default=True)
    tool_calls_executed: int = Field(default=0)