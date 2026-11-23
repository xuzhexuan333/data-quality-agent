"""Durable persistence for finance quality rules, runs, and quarantine records."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from app.database import Database
from app.models import (
    QualityRule,
    QualityRunResult,
    QualityRunSummary,
    QuarantineRecord,
    RuleResult,
    RuleType,
    Severity,
)
from app.quality_rules import (
    DEFAULT_RULES,
    get_rule,
    load_rule_overrides,
    set_rule_enabled as set_memory_rule_enabled,
)


class QualityStore:
    """SQLite-backed repository for quality metadata."""

    def __init__(self, database: Database) -> None:
        self.db = database

    # ----- rules -----------------------------------------------------------

    def sync_rules(self) -> dict[str, bool]:
        now = datetime.now(timezone.utc).isoformat()
        with self.db.connection() as connection:
            for rule in DEFAULT_RULES:
                connection.execute(
                    """
                    INSERT INTO quality_rules (
                        rule_id, rule_name, table_name, column_name, rule_type,
                        severity, threshold_json, description, enabled, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(rule_id) DO UPDATE SET
                        rule_name = excluded.rule_name,
                        table_name = excluded.table_name,
                        column_name = excluded.column_name,
                        rule_type = excluded.rule_type,
                        severity = excluded.severity,
                        threshold_json = excluded.threshold_json,
                        description = excluded.description,
                        updated_at = excluded.updated_at
                    """,
                    (
                        rule.rule_id,
                        rule.rule_name,
                        rule.table_name,
                        rule.column_name,
                        rule.rule_type.value,
                        rule.severity.value,
                        json.dumps(rule.threshold, sort_keys=True),
                        rule.description,
                        1 if rule.enabled else 0,
                        now,
                    ),
                )
            rows = connection.execute("SELECT rule_id, enabled FROM quality_rules").fetchall()
        states = {row["rule_id"]: bool(row["enabled"]) for row in rows}
        load_rule_overrides(states)
        return states

    def set_rule_enabled(self, rule_id: str, enabled: bool) -> QualityRule:
        if get_rule(rule_id) is None:
            raise KeyError(rule_id)
        now = datetime.now(timezone.utc).isoformat()
        with self.db.connection() as connection:
            cursor = connection.execute(
                "UPDATE quality_rules SET enabled = ?, updated_at = ? WHERE rule_id = ?",
                (1 if enabled else 0, now, rule_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(rule_id)
        rule = set_memory_rule_enabled(rule_id, enabled)
        return rule

    # ----- runs ------------------------------------------------------------

    def save_run(
        self,
        run: QualityRunResult,
        quarantine_records: list[QuarantineRecord] | None = None,
    ) -> QualityRunResult:
        records = quarantine_records or []
        stored_run = run.model_copy(update={"quarantine_record_count": len(records)})
        created_at = datetime.now(timezone.utc).isoformat()
        with self.db.connection() as connection:
            connection.execute(
                """
                INSERT INTO quality_runs (
                    run_id, as_of, scope_json, trigger, started_at, finished_at,
                    total_rules, passed_rules, failed_rules, skipped_rules,
                    error_rules, quality_score, abnormal_record_count,
                    quarantine_record_count, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    stored_run.run_id,
                    stored_run.as_of.isoformat(),
                    json.dumps(stored_run.scope),
                    stored_run.trigger,
                    stored_run.started_at.isoformat(),
                    stored_run.finished_at.isoformat(),
                    stored_run.total_rules,
                    stored_run.passed_rules,
                    stored_run.failed_rules,
                    stored_run.skipped_rules,
                    stored_run.error_rules,
                    stored_run.quality_score,
                    stored_run.abnormal_record_count,
                    stored_run.quarantine_record_count,
                    stored_run.status,
                    created_at,
                ),
            )
            for position, result in enumerate(stored_run.results):
                connection.execute(
                    """
                    INSERT INTO rule_results (
                        run_id, rule_id, rule_name, table_name, column_name,
                        rule_type, severity, status, checked_count, failed_count,
                        failed_record_keys_json, evidence_json, duration_ms, error, position
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        stored_run.run_id,
                        result.rule_id,
                        result.rule_name,
                        result.table_name,
                        result.column_name,
                        result.rule_type.value,
                        result.severity.value,
                        result.status,
                        result.checked_count,
                        result.failed_count,
                        json.dumps(result.failed_record_keys, ensure_ascii=False),
                        json.dumps(result.evidence, ensure_ascii=False, sort_keys=True, default=str),
                        result.duration_ms,
                        result.error,
                        position,
                    ),
                )
            for record in records:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO quarantine_records (
                        run_id, rule_id, rule_name, table_name, layer, record_key,
                        record_json, reason, severity, discovered_at, status
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.run_id,
                        record.rule_id,
                        record.rule_name,
                        record.table_name,
                        record.layer,
                        record.record_key,
                        json.dumps(record.record, ensure_ascii=False, sort_keys=True, default=str),
                        record.reason,
                        record.severity.value,
                        record.discovered_at.isoformat(),
                        record.status,
                    ),
                )
        return stored_run

    def get_run(self, run_id: str) -> QualityRunResult | None:
        with self.db.connection(read_only=True) as connection:
            run_row = connection.execute(
                "SELECT * FROM quality_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if run_row is None:
                return None
            result_rows = connection.execute(
                "SELECT * FROM rule_results WHERE run_id = ? ORDER BY position",
                (run_id,),
            ).fetchall()
        results = [self._to_rule_result(row) for row in result_rows]
        return QualityRunResult(
            run_id=run_row["run_id"],
            as_of=run_row["as_of"],
            scope=json.loads(run_row["scope_json"]),
            trigger=run_row["trigger"],
            started_at=run_row["started_at"],
            finished_at=run_row["finished_at"],
            total_rules=run_row["total_rules"],
            passed_rules=run_row["passed_rules"],
            failed_rules=run_row["failed_rules"],
            skipped_rules=run_row["skipped_rules"],
            error_rules=run_row["error_rules"],
            quality_score=run_row["quality_score"],
            abnormal_record_count=run_row["abnormal_record_count"],
            quarantine_record_count=run_row["quarantine_record_count"],
            status=run_row["status"],
            results=results,
            layer_scores=self._layer_scores(results),
        )

    def list_runs(
        self,
        *,
        limit: int = 20,
        table_name: str | None = None,
        status: str | None = None,
    ) -> list[QualityRunSummary]:
        bounded_limit = max(1, min(limit, 100))
        clauses = []
        params: list[Any] = []
        if status:
            clauses.append("r.status = ?")
            params.append(status)
        if table_name:
            clauses.append(
                "EXISTS (SELECT 1 FROM rule_results rr WHERE rr.run_id = r.run_id AND rr.table_name = ?)"
            )
            params.append(table_name)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(bounded_limit)
        with self.db.connection(read_only=True) as connection:
            rows = connection.execute(
                f"""
                SELECT r.*
                FROM quality_runs r
                {where}
                ORDER BY r.started_at DESC, r.rowid DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [self._to_summary(row) for row in rows]

    # ----- helpers ---------------------------------------------------------

    @staticmethod
    def _to_rule_result(row: Any) -> RuleResult:
        return RuleResult(
            rule_id=row["rule_id"],
            rule_name=row["rule_name"],
            table_name=row["table_name"],
            column_name=row["column_name"],
            rule_type=RuleType(row["rule_type"]),
            severity=Severity(row["severity"]),
            status=row["status"],
            checked_count=row["checked_count"],
            failed_count=row["failed_count"],
            failed_record_keys=json.loads(row["failed_record_keys_json"]),
            evidence=json.loads(row["evidence_json"]),
            duration_ms=row["duration_ms"],
            error=row["error"],
        )

    @staticmethod
    def _to_summary(row: Any) -> QualityRunSummary:
        return QualityRunSummary(
            run_id=row["run_id"],
            as_of=row["as_of"],
            scope=json.loads(row["scope_json"]),
            trigger=row["trigger"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            total_rules=row["total_rules"],
            passed_rules=row["passed_rules"],
            failed_rules=row["failed_rules"],
            skipped_rules=row["skipped_rules"],
            error_rules=row["error_rules"],
            quality_score=row["quality_score"],
            abnormal_record_count=row["abnormal_record_count"],
            quarantine_record_count=row["quarantine_record_count"],
            status=row["status"],
        )

    @staticmethod
    def _layer_scores(results: list[RuleResult]) -> dict[str, int]:
        from app.financial_data import TABLES

        weights = {Severity.critical: 4, Severity.high: 3, Severity.medium: 2, Severity.low: 1}
        grouped: dict[str, list[RuleResult]] = {}
        for result in results:
            grouped.setdefault(TABLES[result.table_name].layer, []).append(result)
        scores: dict[str, int] = {}
        for layer, layer_results in grouped.items():
            counted = [result for result in layer_results if result.status != "SKIP"]
            denominator = sum(weights[result.severity] for result in counted)
            earned = sum(weights[result.severity] for result in counted if result.status == "PASS")
            scores[layer] = 100 if denominator == 0 else round(100 * earned / denominator)
        return dict(sorted(scores.items()))
