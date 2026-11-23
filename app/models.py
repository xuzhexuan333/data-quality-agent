from datetime import date, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class Severity(str, Enum):
    low = "LOW"
    medium = "MEDIUM"
    high = "HIGH"
    critical = "CRITICAL"


class DatasetSummary(BaseModel):
    id: str
    name: str
    owner: str
    primary_key: str
    expected_columns: list[str]
    description: str
    last_loaded_at: datetime


class ColumnProfile(BaseModel):
    column: str
    dtype: str
    missing_count: int
    missing_rate: float
    unique_count: int
    sample_values: list[str]


class DatasetProfile(BaseModel):
    dataset: DatasetSummary
    row_count: int
    column_count: int
    columns: list[ColumnProfile]


class QualityFinding(BaseModel):
    check_name: str
    severity: Severity
    column: str | None = None
    message: str
    evidence: dict[str, Any]
    recommendation: str


class BusinessRuleReference(BaseModel):
    rule_id: str
    source: str
    title: str
    text: str
    matched_checks: list[str] = Field(default_factory=list)


class RootCauseHypothesis(BaseModel):
    title: str
    confidence: float = Field(ge=0, le=1)
    supporting_checks: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    recommended_action: str


class LLMAssessment(BaseModel):
    enabled: bool = False
    provider: str = "disabled"
    model: str | None = None
    summary: str | None = None
    risk_level: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] | None = None
    evidence_used: list[str] = Field(default_factory=list)
    suggested_actions: list[str] = Field(default_factory=list)
    evaluation: dict[str, Any] = Field(default_factory=dict)
    cost_estimate_usd: float | None = None
    error: str | None = None


class AgentToolCall(BaseModel):
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    result_preview: dict[str, Any] = Field(default_factory=dict)


class AgentPlanStep(BaseModel):
    round_index: int
    goal: str
    selected_tools: list[str] = Field(default_factory=list)
    rationale: str
    evidence_summary: str | None = None
    remaining_tools: list[str] = Field(default_factory=list)
    stop_reason: Literal[
        "continue",
        "final_answer",
        "report_attached",
        "max_rounds",
        "model_disabled",
        "tool_error",
    ] = "continue"


class VerificationIssue(BaseModel):
    code: str
    severity: Literal["LOW", "MEDIUM", "HIGH"]
    message: str


class ReportVerification(BaseModel):
    passed: bool
    issue_count: int
    evidence_support_rate: float
    checked_rules: list[str]
    issues: list[VerificationIssue] = Field(default_factory=list)


class AgentRunReport(BaseModel):
    trace_id: str | None = None
    dataset: DatasetSummary
    generated_at: datetime
    status: Literal["PASS", "WARN", "FAIL", "DISABLED", "ERROR"]
    final_answer: str
    tool_calls: list[AgentToolCall]
    planning_steps: list[AgentPlanStep] = Field(default_factory=list)
    quality_report: "QualityReport | None" = None
    evaluation: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class QualityReport(BaseModel):
    trace_id: str | None = None
    dataset: DatasetSummary
    generated_at: datetime
    quality_score: int = Field(ge=0, le=100)
    status: Literal["PASS", "WARN", "FAIL"]
    row_count: int
    findings: list[QualityFinding]
    business_rule_references: list[BusinessRuleReference] = Field(default_factory=list)
    likely_causes: list[str]
    root_cause_hypotheses: list[RootCauseHypothesis] = Field(default_factory=list)
    recommended_next_steps: list[str]
    llm_assessment: LLMAssessment = Field(default_factory=LLMAssessment)
    verification: ReportVerification | None = None
    agent_trace: list[str]


class StoredRunTrace(BaseModel):
    trace_id: str
    dataset_id: str
    dataset_name: str
    owner: str
    generated_at: datetime
    status: str
    report_type: Literal["quality_report", "agent_report"]
    summary: dict[str, Any] = Field(default_factory=dict)
    tool_calls: list[AgentToolCall] = Field(default_factory=list)
    evaluation: dict[str, Any] = Field(default_factory=dict)
    fallback_status: str | None = None
    error: str | None = None


class IncidentPatternMemory(BaseModel):
    pattern_id: str
    title: str
    recurrence_count: int
    supporting_checks: list[str] = Field(default_factory=list)
    evidence_trace_ids: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)


class DatasetMemorySummary(BaseModel):
    dataset_id: str
    trace_count: int
    latest_generated_at: datetime | None = None
    recurring_checks: list[str] = Field(default_factory=list)
    recurring_root_causes: list[str] = Field(default_factory=list)
    incident_patterns: list[IncidentPatternMemory] = Field(default_factory=list)
    recent_traces: list[StoredRunTrace] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Financial Data Quality Agent contracts (Phase 1)
# ---------------------------------------------------------------------------


class RuleType(str, Enum):
    schema = "schema"
    not_null = "not_null"
    unique = "unique"
    range = "range"
    enum = "enum"
    foreign_key = "foreign_key"
    freshness = "freshness"
    volume = "volume"
    cross_table = "cross_table"
    scd2 = "scd2"


class QualityRule(BaseModel):
    rule_id: str
    rule_name: str
    table_name: str
    column_name: str | None = None
    rule_type: RuleType
    severity: Severity
    threshold: dict[str, Any] = Field(default_factory=dict)
    description: str
    enabled: bool = True


class RuleResult(BaseModel):
    rule_id: str
    rule_name: str
    table_name: str
    column_name: str | None = None
    rule_type: RuleType
    severity: Severity
    status: Literal["PASS", "FAIL", "SKIP", "ERROR"]
    checked_count: int = 0
    failed_count: int = 0
    failed_record_keys: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)
    duration_ms: int = 0
    error: str | None = None


class QualityRunResult(BaseModel):
    run_id: str
    as_of: datetime
    scope: list[str]
    trigger: Literal["manual", "api", "scheduled"]
    started_at: datetime
    finished_at: datetime
    total_rules: int
    passed_rules: int
    failed_rules: int
    skipped_rules: int
    error_rules: int = 0
    quality_score: int = Field(ge=0, le=100)
    abnormal_record_count: int
    quarantine_record_count: int = 0
    status: Literal["PASS", "WARN", "FAIL", "ERROR"]
    results: list[RuleResult] = Field(default_factory=list)
    layer_scores: dict[str, int] = Field(default_factory=dict)


class QualityRunSummary(BaseModel):
    run_id: str
    as_of: datetime
    scope: list[str]
    trigger: Literal["manual", "api", "scheduled"]
    started_at: datetime
    finished_at: datetime
    total_rules: int
    passed_rules: int
    failed_rules: int
    skipped_rules: int
    error_rules: int = 0
    quality_score: int
    abnormal_record_count: int
    quarantine_record_count: int = 0
    status: Literal["PASS", "WARN", "FAIL", "ERROR"]


class TableColumn(BaseModel):
    name: str
    data_type: str
    nullable: bool
    primary_key: bool = False
    description: str | None = None


class TableSchema(BaseModel):
    table_name: str
    layer: str
    description: str
    primary_key: str
    row_count: int
    columns: list[TableColumn] = Field(default_factory=list)


class FinancialColumnProfile(BaseModel):
    column: str
    dtype: str
    missing_count: int
    missing_rate: float
    unique_count: int
    sample_values: list[str] = Field(default_factory=list)
    top_values: list[dict[str, Any]] = Field(default_factory=list)
    numeric_count: int | None = None
    numeric_invalid_count: int | None = None
    min_value: float | None = None
    max_value: float | None = None
    mean_value: float | None = None
    median_value: float | None = None


class FinancialTableProfile(BaseModel):
    table_name: str
    layer: str
    row_count: int
    column_count: int
    generated_at: datetime
    columns: list[FinancialColumnProfile] = Field(default_factory=list)


class MetricComparison(BaseModel):
    metric: str
    source_table: str
    target_table: str
    source_value: float
    target_value: float
    difference: float
    tolerance: float
    passed: bool


class ConsistencyDifference(BaseModel):
    dimension: str
    key: str
    metric: str
    source_value: float
    target_value: float
    difference: float
    tolerance: float
    reason_candidates: list[str] = Field(default_factory=list)


class ConsistencyCheckResult(BaseModel):
    rule_id: str
    rule_name: str
    status: Literal["PASS", "FAIL", "ERROR"]
    source_layer: str
    source_table: str
    target_layer: str
    target_table: str
    compared_rows: int
    difference_count: int
    metrics: list[MetricComparison] = Field(default_factory=list)
    differences: list[ConsistencyDifference] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)
    lineage_paths: list[list[str]] = Field(default_factory=list)
    duration_ms: int = 0
    error: str | None = None


class ConsistencyReport(BaseModel):
    as_of: datetime
    date_from: date
    date_to: date
    generated_at: datetime
    status: Literal["PASS", "FAIL", "ERROR"]
    check_count: int
    passed_count: int
    failed_count: int
    error_count: int = 0
    checks: list[ConsistencyCheckResult] = Field(default_factory=list)


class LineageNode(BaseModel):
    table_name: str
    layer: str
    description: str
    row_count: int = 0


class LineageEdge(BaseModel):
    source_table: str
    target_table: str
    transform: str
    sql_file: str
    description: str


class LineageGraph(BaseModel):
    layers: list[str] = Field(default_factory=list)
    nodes: list[LineageNode] = Field(default_factory=list)
    edges: list[LineageEdge] = Field(default_factory=list)


class LineageImpact(BaseModel):
    table_name: str
    layer: str
    severity: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    downstream_tables: list[str] = Field(default_factory=list)
    affected_rules: list[str] = Field(default_factory=list)
    lineage_paths: list[list[str]] = Field(default_factory=list)
    summary: str


class QuarantineRecord(BaseModel):
    id: int | None = None
    run_id: str
    rule_id: str
    rule_name: str
    table_name: str
    layer: str
    record_key: str
    record: dict[str, Any] = Field(default_factory=dict)
    reason: str
    severity: Severity
    discovered_at: datetime
    status: Literal["OPEN", "ACKNOWLEDGED", "IGNORED"] = "OPEN"


class QuarantinePage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[QuarantineRecord] = Field(default_factory=list)


class AgentSuggestion(BaseModel):
    rule_id: str
    title: str
    read_only: bool = True
    root_cause_candidates: list[str] = Field(default_factory=list)
    suggested_actions: list[str] = Field(default_factory=list)
    verification_steps: list[str] = Field(default_factory=list)
    evidence_keys: list[str] = Field(default_factory=list)


class AgentVerification(BaseModel):
    passed: bool
    issue_count: int
    issues: list[VerificationIssue] = Field(default_factory=list)
    checked_rules: list[str] = Field(default_factory=list)


class FinancialAgentReport(BaseModel):
    agent_run_id: str
    question: str
    generated_at: datetime
    status: Literal["PASS", "WARN", "FAIL", "DEGRADED", "ERROR"]
    llm_enabled: bool
    fallback_status: str | None = None
    model: str | None = None
    final_answer: str
    tool_calls: list[AgentToolCall] = Field(default_factory=list)
    quality_run: QualityRunResult | None = None
    consistency: ConsistencyReport | None = None
    suggestions: list[AgentSuggestion] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    verification: AgentVerification
    latency_ms: int = 0
    tokens: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class AgentRunSummary(BaseModel):
    agent_run_id: str
    question: str
    status: str
    llm_enabled: bool
    fallback_status: str | None = None
    model: str | None = None
    quality_run_id: str | None = None
    latency_ms: int = 0
    created_at: datetime


class DashboardTrendPoint(BaseModel):
    run_id: str
    started_at: datetime
    quality_score: int
    status: str
    failed_rules: int


class DashboardConsistencySummary(BaseModel):
    status: str
    check_count: int
    passed_count: int
    failed_count: int
    failed_rule_ids: list[str] = Field(default_factory=list)


class DashboardQuarantineSummary(BaseModel):
    total: int = 0
    open_count: int = 0
    by_severity: dict[str, int] = Field(default_factory=dict)
    by_table: dict[str, int] = Field(default_factory=dict)


class FinanceDashboardSummary(BaseModel):
    generated_at: datetime
    latest_run: QualityRunSummary | None = None
    table_scores: dict[str, int] = Field(default_factory=dict)
    layer_scores: dict[str, int] = Field(default_factory=dict)
    rule_pass_rate: float = 0.0
    failed_by_severity: dict[str, int] = Field(default_factory=dict)
    failed_by_rule_type: dict[str, int] = Field(default_factory=dict)
    trend: list[DashboardTrendPoint] = Field(default_factory=list)
    consistency: DashboardConsistencySummary | None = None
    quarantine: DashboardQuarantineSummary
