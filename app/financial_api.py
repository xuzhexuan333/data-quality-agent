"""Additive /finance API router for the financial quality platform."""

from __future__ import annotations

import threading
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.consistency_checker import ConsistencyChecker
from app.data_lineage import build_lineage_graph, impact_for_table
from app.finance_dashboard import build_dashboard_summary, render_finance_dashboard
from app.financial_agent import FinancialAgent
from app.financial_checks import FinancialQualityEngine
from app.financial_data import FIN_AS_OF, FinanceRepository, list_layers
from app.financial_profiler import FinancialProfiler
from app.models import (
    AgentRunSummary,
    ConsistencyReport,
    FinanceDashboardSummary,
    FinancialAgentReport,
    FinancialTableProfile,
    LineageGraph,
    LineageImpact,
    QualityRule,
    QualityRunResult,
    QualityRunSummary,
    QuarantinePage,
    QuarantineRecord,
    RuleType,
    TableSchema,
)
from app.quality_rules import filter_rules, get_rule, reset_rule_overrides
from app.quarantine import QUARANTINE_STATUSES, QuarantineService

router = APIRouter(prefix="/finance", tags=["finance"])

_repository: FinanceRepository | None = None
_repository_lock = threading.Lock()


class QualityRunRequest(BaseModel):
    tables: list[str] | None = None
    rule_ids: list[str] | None = None
    as_of: datetime = Field(default=FIN_AS_OF)
    trigger: Literal["manual", "api", "scheduled"] = "manual"


class RuleUpdateRequest(BaseModel):
    enabled: bool


class QuarantineStatusRequest(BaseModel):
    status: Literal["OPEN", "ACKNOWLEDGED", "IGNORED"]


class AgentQueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    tables: list[str] | None = None
    run_id: str | None = None
    as_of: datetime = Field(default=FIN_AS_OF)


def get_finance_repository() -> FinanceRepository:
    global _repository
    if _repository is None:
        with _repository_lock:
            if _repository is None:
                _repository = FinanceRepository()
    return _repository


def reset_finance_state() -> None:
    """Test helper: drop the cached repository and in-memory rule overrides."""
    global _repository
    with _repository_lock:
        _repository = None
    reset_rule_overrides()


def _require_table(repository: FinanceRepository, table_name: str) -> None:
    if table_name not in repository.table_names():
        raise HTTPException(status_code=404, detail=f"Unknown finance table: {table_name}")


def _require_rule(rule_id: str) -> None:
    if get_rule(rule_id) is None:
        raise HTTPException(status_code=404, detail=f"Unknown rule: {rule_id}")


@router.get("/catalog", response_model=list[TableSchema])
def get_catalog(layer: str | None = Query(default=None)):
    if layer is not None and layer not in list_layers():
        raise HTTPException(status_code=404, detail=f"Unknown finance layer: {layer}")
    return get_finance_repository().list_table_schemas(layer)


@router.get("/tables/{table_name}/schema", response_model=TableSchema)
def get_table_schema(table_name: str):
    try:
        return get_finance_repository().get_table_schema(table_name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/tables/{table_name}/profile", response_model=FinancialTableProfile)
def get_table_profile(table_name: str):
    repository = get_finance_repository()
    try:
        repository.table_meta(table_name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FinancialProfiler(repository).profile(table_name)


@router.get("/rules", response_model=list[QualityRule])
def list_rules(
    table_name: str | None = Query(default=None),
    rule_type: str | None = Query(default=None),
    enabled: bool | None = Query(default=None),
):
    try:
        parsed_type = RuleType(rule_type) if rule_type else None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Unknown rule_type: {rule_type}") from exc
    # Ensure persisted enabled/disabled states are loaded before filtering.
    get_finance_repository()
    return filter_rules(table_name=table_name, rule_type=parsed_type, enabled=enabled)


@router.patch("/rules/{rule_id}", response_model=QualityRule)
def update_rule(rule_id: str, request: RuleUpdateRequest):
    _require_rule(rule_id)
    return get_finance_repository().set_rule_enabled(rule_id, request.enabled)


@router.get("/consistency", response_model=ConsistencyReport)
def get_consistency(
    as_of: datetime = Query(default=FIN_AS_OF),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
):
    try:
        return ConsistencyChecker(get_finance_repository()).run(
            as_of=as_of,
            date_from=date_from,
            date_to=date_to,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/lineage", response_model=LineageGraph)
def get_lineage():
    return build_lineage_graph(get_finance_repository())


@router.get("/lineage/impact", response_model=LineageImpact)
def get_lineage_impact(table: str = Query(min_length=1)):
    try:
        return impact_for_table(get_finance_repository(), table)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/quality-runs", response_model=QualityRunResult)
def create_quality_run(request: QualityRunRequest):
    repository = get_finance_repository()
    engine = FinancialQualityEngine(repository)
    try:
        run = engine.run(
            tables=request.tables,
            rule_ids=request.rule_ids,
            as_of=request.as_of,
            trigger=request.trigger,
        )
        return repository.persist_quality_run(run)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/agent/query", response_model=FinancialAgentReport)
def query_financial_agent(request: AgentQueryRequest):
    repository = get_finance_repository()
    if request.tables:
        for table in request.tables:
            _require_table(repository, table)
    try:
        report = FinancialAgent().run(
            request.question,
            repository,
            tables=request.tables,
            run_id=request.run_id,
            as_of=request.as_of,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return repository.save_agent_report(report)


@router.get("/agent/runs", response_model=list[AgentRunSummary])
def list_agent_runs(
    limit: int = Query(default=20, ge=1, le=100),
    status: str | None = Query(default=None),
):
    if status is not None and status not in {"PASS", "WARN", "FAIL", "DEGRADED", "ERROR"}:
        raise HTTPException(status_code=422, detail=f"Unknown agent status: {status}")
    return get_finance_repository().list_agent_runs(limit=limit, status=status)


@router.get("/agent/runs/{agent_run_id}", response_model=FinancialAgentReport)
def get_agent_run(agent_run_id: str):
    report = get_finance_repository().get_agent_report(agent_run_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Agent run not found")
    return report


@router.get("/quality-runs", response_model=list[QualityRunSummary])
def list_quality_runs(
    limit: int = Query(default=20, ge=1, le=100),
    table: str | None = Query(default=None),
    status: str | None = Query(default=None),
):
    repository = get_finance_repository()
    if table is not None:
        _require_table(repository, table)
    if status is not None and status not in {"PASS", "WARN", "FAIL", "ERROR"}:
        raise HTTPException(status_code=422, detail=f"Unknown run status: {status}")
    return repository.list_quality_runs(limit=limit, table_name=table, status=status)


@router.get("/quality-runs/{run_id}", response_model=QualityRunResult)
def get_quality_run(run_id: str):
    run = get_finance_repository().get_quality_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Quality run not found")
    return run


@router.get("/quarantine", response_model=QuarantinePage)
def list_quarantine(
    table: str | None = Query(default=None),
    rule_id: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    status: str | None = Query(default=None),
    run_id: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    repository = get_finance_repository()
    if table is not None:
        _require_table(repository, table)
    if rule_id is not None:
        _require_rule(rule_id)
    normalized_severity = severity.upper() if severity else None
    if normalized_severity and normalized_severity not in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}:
        raise HTTPException(status_code=422, detail=f"Unknown severity: {severity}")
    normalized_status = status.upper() if status else None
    if normalized_status and normalized_status not in QUARANTINE_STATUSES:
        raise HTTPException(status_code=422, detail=f"Unknown quarantine status: {status}")
    total, items = QuarantineService(repository).list_records(
        table_name=table,
        rule_id=rule_id,
        severity=normalized_severity,
        status=normalized_status,
        run_id=run_id,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )
    return QuarantinePage(total=total, limit=limit, offset=offset, items=items)


@router.get("/quarantine/export.csv")
def export_quarantine(
    table: str | None = Query(default=None),
    rule_id: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    status: str | None = Query(default=None),
    run_id: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
):
    repository = get_finance_repository()
    if table is not None:
        _require_table(repository, table)
    if rule_id is not None:
        _require_rule(rule_id)
    normalized_severity = severity.upper() if severity else None
    if normalized_severity and normalized_severity not in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}:
        raise HTTPException(status_code=422, detail=f"Unknown severity: {severity}")
    normalized_status = status.upper() if status else None
    if normalized_status and normalized_status not in QUARANTINE_STATUSES:
        raise HTTPException(status_code=422, detail=f"Unknown quarantine status: {status}")
    csv_text = QuarantineService(repository).export_csv(
        table_name=table,
        rule_id=rule_id,
        severity=normalized_severity,
        status=normalized_status,
        run_id=run_id,
        date_from=date_from,
        date_to=date_to,
    )
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="quarantine.csv"'},
    )


@router.patch("/quarantine/{record_id}", response_model=QuarantineRecord)
def update_quarantine_status(record_id: int, request: QuarantineStatusRequest):
    try:
        record = QuarantineService(get_finance_repository()).update_status(record_id, request.status)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if record is None:
        raise HTTPException(status_code=404, detail="Quarantine record not found")
    return record


@router.get("/quarantine/{record_id}", response_model=QuarantineRecord)
def get_quarantine_record(record_id: int):
    record = QuarantineService(get_finance_repository()).get_record(record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Quarantine record not found")
    return record


@router.get("/dashboard/summary", response_model=FinanceDashboardSummary)
def get_dashboard_summary(trend_limit: int = Query(default=20, ge=1, le=100)):
    return build_dashboard_summary(get_finance_repository(), trend_limit=trend_limit)


@router.get("/dashboard", response_class=HTMLResponse)
def finance_dashboard():
    return render_finance_dashboard("overview")


@router.get("/dashboard/quality", response_class=HTMLResponse)
def finance_dashboard_quality():
    return render_finance_dashboard("quality")


@router.get("/dashboard/quarantine", response_class=HTMLResponse)
def finance_dashboard_quarantine():
    return render_finance_dashboard("quarantine")


@router.get("/dashboard/consistency", response_class=HTMLResponse)
def finance_dashboard_consistency():
    return render_finance_dashboard("consistency")


@router.get("/dashboard/agent", response_class=HTMLResponse)
def finance_dashboard_agent():
    return render_finance_dashboard("agent")
