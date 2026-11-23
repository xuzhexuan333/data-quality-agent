"""Additive /finance API router for the Phase 1 financial quality engine."""

from __future__ import annotations

import threading
from collections import OrderedDict
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.consistency_checker import ConsistencyChecker
from app.data_lineage import build_lineage_graph, impact_for_table
from app.financial_checks import FinancialQualityEngine
from app.financial_data import FIN_AS_OF, FinanceRepository, list_layers
from app.financial_profiler import FinancialProfiler
from app.models import (
    ConsistencyReport,
    FinancialTableProfile,
    LineageGraph,
    LineageImpact,
    QualityRule,
    QualityRunResult,
    QualityRunSummary,
    RuleType,
    TableSchema,
)
from app.quality_rules import (
    filter_rules,
    get_rule,
    reset_rule_overrides,
    set_rule_enabled,
)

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


class _RunStore:
    def __init__(self, max_runs: int = 50) -> None:
        self.max_runs = max_runs
        self._runs: OrderedDict[str, QualityRunResult] = OrderedDict()
        self._lock = threading.Lock()

    def save(self, run: QualityRunResult) -> QualityRunResult:
        with self._lock:
            self._runs[run.run_id] = run
            self._runs.move_to_end(run.run_id)
            while len(self._runs) > self.max_runs:
                self._runs.popitem(last=False)
        return run

    def get(self, run_id: str) -> QualityRunResult | None:
        with self._lock:
            return self._runs.get(run_id)

    def list(
        self,
        *,
        limit: int = 20,
        table_name: str | None = None,
        status: str | None = None,
    ) -> list[QualityRunSummary]:
        with self._lock:
            runs = list(reversed(self._runs.values()))
        summaries = []
        for run in runs:
            if status and run.status != status:
                continue
            if table_name and not any(result.table_name == table_name for result in run.results):
                continue
            summaries.append(_run_summary(run))
            if len(summaries) >= limit:
                break
        return summaries

    def clear(self) -> None:
        with self._lock:
            self._runs.clear()


_run_store = _RunStore()


def get_finance_repository() -> FinanceRepository:
    global _repository
    if _repository is None:
        with _repository_lock:
            if _repository is None:
                _repository = FinanceRepository()
    return _repository


def reset_finance_state() -> None:
    """Test helper: drop cached repository, run history, and rule overrides."""
    global _repository
    with _repository_lock:
        _repository = None
    _run_store.clear()
    reset_rule_overrides()


def get_run_store() -> _RunStore:
    return _run_store


def _run_summary(run: QualityRunResult) -> QualityRunSummary:
    return QualityRunSummary(
        run_id=run.run_id,
        as_of=run.as_of,
        scope=run.scope,
        trigger=run.trigger,
        started_at=run.started_at,
        finished_at=run.finished_at,
        total_rules=run.total_rules,
        passed_rules=run.passed_rules,
        failed_rules=run.failed_rules,
        skipped_rules=run.skipped_rules,
        error_rules=run.error_rules,
        quality_score=run.quality_score,
        abnormal_record_count=run.abnormal_record_count,
        status=run.status,
    )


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
    return filter_rules(table_name=table_name, rule_type=parsed_type, enabled=enabled)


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


@router.patch("/rules/{rule_id}", response_model=QualityRule)
def update_rule(rule_id: str, request: RuleUpdateRequest):
    if get_rule(rule_id) is None:
        raise HTTPException(status_code=404, detail=f"Unknown rule: {rule_id}")
    return set_rule_enabled(rule_id, request.enabled)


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
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _run_store.save(run)


@router.get("/quality-runs", response_model=list[QualityRunSummary])
def list_quality_runs(
    limit: int = Query(default=20, ge=1, le=100),
    table: str | None = Query(default=None),
    status: str | None = Query(default=None),
):
    if table is not None and table not in get_finance_repository().table_names():
        raise HTTPException(status_code=404, detail=f"Unknown finance table: {table}")
    if status is not None and status not in {"PASS", "WARN", "FAIL", "ERROR"}:
        raise HTTPException(status_code=422, detail=f"Unknown run status: {status}")
    return _run_store.list(limit=limit, table_name=table, status=status)


@router.get("/quality-runs/{run_id}", response_model=QualityRunResult)
def get_quality_run(run_id: str):
    run = _run_store.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Quality run not found")
    return run
