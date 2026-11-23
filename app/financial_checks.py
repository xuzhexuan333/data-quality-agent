"""Deterministic financial quality rule engine (SQL + Pandas profiling entry)."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.consistency_checker import ConsistencyChecker
from app.financial_data import FIN_AS_OF, FinanceRepository, TABLES
from app.models import (
    ConsistencyReport,
    QualityRule,
    QualityRunResult,
    RuleResult,
    RuleType,
    Severity,
)
from app.quality_rules import all_rules
from app.sql_checks import get_sql_check

SEVERITY_WEIGHTS: dict[Severity, int] = {
    Severity.critical: 4,
    Severity.high: 3,
    Severity.medium: 2,
    Severity.low: 1,
}

INTERNAL_COLUMNS = {"row_id"}


class FinancialQualityEngine:
    """Runs the typed rule catalog against the SQLite warehouse."""

    def __init__(self, repository: FinanceRepository) -> None:
        self.repository = repository

    def run(
        self,
        *,
        tables: list[str] | None = None,
        rule_ids: list[str] | None = None,
        as_of: datetime | None = None,
        trigger: str = "api",
    ) -> QualityRunResult:
        started_at = datetime.now(timezone.utc)
        effective_as_of = self._normalize_as_of(as_of)
        selected = self._select_rules(tables=tables, rule_ids=rule_ids)
        scope = self._resolve_scope(tables=tables, rules=selected)

        row_counts: dict[str, int] = {}
        results: list[RuleResult] = []
        consistency_report = None
        if any(rule.rule_type == RuleType.cross_table for rule in selected):
            consistency_report = ConsistencyChecker(self.repository).run(as_of=effective_as_of)
        for rule in selected:
            result = self._execute_rule(rule, effective_as_of, row_counts, consistency_report)
            results.append(result)

        finished_at = datetime.now(timezone.utc)
        passed_rules = sum(1 for result in results if result.status == "PASS")
        failed_rules = sum(1 for result in results if result.status == "FAIL")
        skipped_rules = sum(1 for result in results if result.status == "SKIP")
        error_rules = sum(1 for result in results if result.status == "ERROR")
        score = self._score(results)
        status = self._run_status(results, score, error_rules)
        abnormal_record_count = self._count_abnormal_records(results)

        return QualityRunResult(
            run_id=f"finrun_{finished_at.strftime('%Y%m%dT%H%M%SZ')}_{uuid4().hex[:8]}",
            as_of=effective_as_of,
            scope=scope,
            trigger=trigger if trigger in {"manual", "api", "scheduled"} else "api",
            started_at=started_at,
            finished_at=finished_at,
            total_rules=len(results),
            passed_rules=passed_rules,
            failed_rules=failed_rules,
            skipped_rules=skipped_rules,
            error_rules=error_rules,
            quality_score=score,
            abnormal_record_count=abnormal_record_count,
            status=status,
            results=results,
            layer_scores=self._layer_scores(results),
        )

    # ----- selection -------------------------------------------------------

    def _select_rules(
        self,
        *,
        tables: list[str] | None,
        rule_ids: list[str] | None,
    ) -> list[QualityRule]:
        if tables:
            unknown_tables = sorted(set(tables) - set(TABLES))
            if unknown_tables:
                raise ValueError(f"Unknown finance table(s): {', '.join(unknown_tables)}")
        rules = all_rules()
        if tables:
            requested = set(tables)
            rules = [rule for rule in rules if rule.table_name in requested]
        if rule_ids:
            requested_ids = set(rule_ids)
            known_ids = {rule.rule_id for rule in rules}
            unknown_ids = sorted(requested_ids - known_ids)
            if unknown_ids:
                raise ValueError(f"Unknown or out-of-scope rule(s): {', '.join(unknown_ids)}")
            rules = [rule for rule in rules if rule.rule_id in requested_ids]
        return rules

    def _resolve_scope(self, *, tables: list[str] | None, rules: list[QualityRule]) -> list[str]:
        if tables:
            return sorted(set(tables))
        return sorted({rule.table_name for rule in rules})

    # ----- execution -------------------------------------------------------

    def _execute_rule(
        self,
        rule: QualityRule,
        as_of: datetime,
        row_counts: dict[str, int],
        consistency_report: ConsistencyReport | None = None,
    ) -> RuleResult:
        started = time.perf_counter()
        try:
            if not rule.enabled:
                return self._result(
                    rule,
                    status="SKIP",
                    checked_count=0,
                    failed_count=0,
                    failed_record_keys=[],
                    evidence={"reason": "rule_disabled"},
                    started=started,
                )
            if rule.rule_type == RuleType.cross_table:
                outcome = self._run_cross_table_rule(rule, consistency_report)
            elif rule.rule_id == "FIN-SCH-001":
                outcome = self._run_schema_rule(rule)
            else:
                spec = get_sql_check(rule.rule_id)
                if spec is None:
                    return self._result(
                        rule,
                        status="ERROR",
                        checked_count=0,
                        failed_count=0,
                        failed_record_keys=[],
                        evidence={"reason": "no_sql_implementation"},
                        started=started,
                        error="No SQL implementation registered for this rule",
                    )
                if spec.mode == "aggregate":
                    outcome = self._run_aggregate_sql(rule, spec.sql, as_of)
                else:
                    checked_count = row_counts.get(rule.table_name)
                    if checked_count is None:
                        checked_count = self.repository.table_count(rule.table_name)
                        row_counts[rule.table_name] = checked_count
                    outcome = self._run_row_sql(rule, spec.sql, as_of, checked_count)
            return self._result(rule, started=started, **outcome)
        except Exception as exc:  # noqa: BLE001 - surfaced as a rule-level error
            return self._result(
                rule,
                status="ERROR",
                checked_count=0,
                failed_count=0,
                failed_record_keys=[],
                evidence={"reason": "rule_execution_error"},
                started=started,
                error=f"{exc.__class__.__name__}: {exc}",
            )

    def _run_schema_rule(self, rule: QualityRule) -> dict[str, Any]:
        expected = [str(column) for column in rule.threshold.get("required_columns", [])]
        actual = self.repository.actual_columns(rule.table_name)
        actual_set = set(actual)
        missing = [column for column in expected if column not in actual_set]
        unexpected = sorted(actual_set - set(expected) - INTERNAL_COLUMNS)
        return {
            "status": "FAIL" if missing else "PASS",
            "checked_count": len(expected),
            "failed_count": len(missing),
            "failed_record_keys": [],
            "evidence": {
                "required_columns": expected,
                "missing_columns": missing,
                "unexpected_columns": unexpected,
                "threshold": rule.threshold,
            },
        }

    def _run_cross_table_rule(
        self,
        rule: QualityRule,
        report: ConsistencyReport | None,
    ) -> dict[str, Any]:
        if report is None:
            return {
                "status": "ERROR",
                "checked_count": 0,
                "failed_count": 0,
                "failed_record_keys": [],
                "evidence": {"reason": "consistency_report_unavailable"},
                "error": "Consistency report was not built for this run",
            }
        check = next((item for item in report.checks if item.rule_id == rule.rule_id), None)
        if check is None:
            return {
                "status": "ERROR",
                "checked_count": 0,
                "failed_count": 0,
                "failed_record_keys": [],
                "evidence": {"reason": "consistency_check_not_found"},
                "error": f"Consistency check not found for {rule.rule_id}",
            }
        evidence: dict[str, Any] = {
            "threshold": rule.threshold,
            "source_table": check.source_table,
            "target_table": check.target_table,
            "date_from": check.evidence.get("date_from"),
            "date_to": check.evidence.get("date_to"),
            "metrics": [metric.model_dump(mode="json") for metric in check.metrics],
            "sample_differences": [difference.model_dump(mode="json") for difference in check.differences[:10]],
            "lineage_paths": check.lineage_paths,
        }
        evidence.update({key: value for key, value in check.evidence.items() if key not in {"failed_keys", "sample_differences"}})
        outcome: dict[str, Any] = {
            "status": check.status,
            "checked_count": check.compared_rows,
            "failed_count": check.difference_count,
            "failed_record_keys": list(check.evidence.get("failed_keys", []))[:200],
            "evidence": evidence,
        }
        if check.status == "ERROR":
            outcome["error"] = check.error or "Consistency check failed"
        return outcome


    def _run_row_sql(
        self,
        rule: QualityRule,
        sql: str,
        as_of: datetime,
        checked_count: int,
    ) -> dict[str, Any]:
        rows = self.repository.query(sql, self._params(rule, as_of))
        keys: list[str] = []
        seen = set()
        for row in rows:
            key = str(row.get("record_key"))
            if key not in seen:
                seen.add(key)
                keys.append(key)
        samples = [self._clean_row(row) for row in rows[:5]]
        evidence: dict[str, Any] = {
            "threshold": rule.threshold,
            "failed_rows": len(rows),
            "sample_failures": samples,
        }
        return {
            "status": "FAIL" if rows else "PASS",
            "checked_count": checked_count,
            "failed_count": len(rows),
            "failed_record_keys": keys,
            "evidence": evidence,
        }

    def _run_aggregate_sql(
        self,
        rule: QualityRule,
        sql: str,
        as_of: datetime,
    ) -> dict[str, Any]:
        rows = self.repository.query(sql, self._params(rule, as_of))
        if not rows:
            return {
                "status": "ERROR",
                "checked_count": 1,
                "failed_count": 0,
                "failed_record_keys": [],
                "evidence": {"reason": "aggregate_query_returned_no_rows"},
                "error": "Aggregate rule returned no rows",
            }
        payload = dict(rows[0])
        failed = bool(payload.pop("failed", 1))
        evidence = {"threshold": rule.threshold, **self._clean_row(payload)}
        return {
            "status": "FAIL" if failed else "PASS",
            "checked_count": 1,
            "failed_count": 1 if failed else 0,
            "failed_record_keys": [],
            "evidence": evidence,
        }

    def _params(self, rule: QualityRule, as_of: datetime) -> dict[str, Any]:
        params: dict[str, Any] = {"as_of": as_of.isoformat()}
        if rule.rule_id == "FIN-RNG-006":
            params["max_amount"] = rule.threshold.get("value", 5_000_000)
        if rule.rule_id == "FIN-FRE-011":
            params["max_age_hours"] = rule.threshold.get("max_age_hours", 24)
        if rule.rule_id == "FIN-VOL-012":
            params["min_ratio"] = rule.threshold.get("min_ratio", 0.7)
        return params

    # ----- result helpers --------------------------------------------------

    @staticmethod
    def _normalize_as_of(as_of: datetime | None) -> datetime:
        value = as_of or FIN_AS_OF
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _result(
        self,
        rule: QualityRule,
        *,
        status: str,
        checked_count: int,
        failed_count: int,
        failed_record_keys: list[str],
        evidence: dict[str, Any],
        started: float,
        error: str | None = None,
    ) -> RuleResult:
        return RuleResult(
            rule_id=rule.rule_id,
            rule_name=rule.rule_name,
            table_name=rule.table_name,
            column_name=rule.column_name,
            rule_type=rule.rule_type,
            severity=rule.severity,
            status=status,  # type: ignore[arg-type]
            checked_count=checked_count,
            failed_count=failed_count,
            failed_record_keys=failed_record_keys,
            evidence=evidence,
            duration_ms=max(0, int((time.perf_counter() - started) * 1000)),
            error=error,
        )

    @staticmethod
    def _clean_row(row: dict[str, Any]) -> dict[str, Any]:
        cleaned: dict[str, Any] = {}
        for key, value in row.items():
            if key == "failed":
                continue
            if isinstance(value, float):
                cleaned[key] = round(value, 4)
            else:
                cleaned[key] = value
        return cleaned

    @staticmethod
    def _score(results: list[RuleResult]) -> int:
        counted = [result for result in results if result.status != "SKIP"]
        denominator = sum(SEVERITY_WEIGHTS[result.severity] for result in counted)
        if denominator == 0:
            return 100
        earned = sum(
            SEVERITY_WEIGHTS[result.severity]
            for result in counted
            if result.status == "PASS"
        )
        return max(0, min(100, round(100 * earned / denominator)))

    @staticmethod
    def _run_status(results: list[RuleResult], score: int, error_rules: int) -> str:
        if results and error_rules == len(results):
            return "ERROR"
        critical_failure = any(
            result.status == "FAIL" and result.severity == Severity.critical for result in results
        )
        if critical_failure or score < 70:
            return "FAIL"
        if any(result.status in {"FAIL", "ERROR"} for result in results) or score < 90:
            return "WARN"
        return "PASS"

    @staticmethod
    def _count_abnormal_records(results: list[RuleResult]) -> int:
        keys = {
            (result.table_name, key)
            for result in results
            if result.status == "FAIL"
            for key in result.failed_record_keys
        }
        return len(keys)

    def _layer_scores(self, results: list[RuleResult]) -> dict[str, int]:
        grouped: dict[str, list[RuleResult]] = {}
        for result in results:
            layer = TABLES[result.table_name].layer
            grouped.setdefault(layer, []).append(result)
        return {layer: self._score(grouped[layer]) for layer in sorted(grouped)}
