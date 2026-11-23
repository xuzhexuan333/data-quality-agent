"""Cross-layer consistency checks for ODS, DWD, DWS, and ADS."""

from __future__ import annotations

import time
from datetime import date, datetime, timezone
from typing import Any

from app.data_lineage import lineage_paths
from app.financial_data import FIN_AS_OF, TABLES, FinanceRepository
from app.models import (
    ConsistencyCheckResult,
    ConsistencyDifference,
    ConsistencyReport,
    MetricComparison,
)
from app.quality_rules import all_rules

AMOUNT_TOLERANCE = 0.01
COUNT_TOLERANCE = 0
DAILY_CHECKS: tuple[dict[str, Any], ...] = (
    {
        "rule_id": "FIN-XCHK-101",
        "metric": "transaction_count",
        "source_table": "ods_transactions",
        "source_date_expr": "date(transaction_time)",
        "source_value_expr": "COUNT(*)",
        "target_table": "dwd_transactions",
        "target_date_expr": "date(transaction_time)",
        "target_value_expr": "COUNT(*)",
        "tolerance": COUNT_TOLERANCE,
    },
    {
        "rule_id": "FIN-XCHK-102",
        "metric": "total_amount",
        "source_table": "ods_transactions",
        "source_date_expr": "date(transaction_time)",
        "source_value_expr": "ROUND(SUM(CAST(amount AS REAL)), 2)",
        "target_table": "dwd_transactions",
        "target_date_expr": "date(transaction_time)",
        "target_value_expr": "ROUND(SUM(CAST(amount AS REAL)), 2)",
        "tolerance": AMOUNT_TOLERANCE,
    },
    {
        "rule_id": "FIN-XCHK-103",
        "metric": "total_amount",
        "source_table": "dwd_transactions",
        "source_date_expr": "date(transaction_time)",
        "source_value_expr": "ROUND(SUM(CAST(amount AS REAL)), 2)",
        "target_table": "dws_daily_transaction_summary",
        "target_date_expr": "summary_date",
        "target_value_expr": "ROUND(SUM(total_amount), 2)",
        "tolerance": AMOUNT_TOLERANCE,
    },
    {
        "rule_id": "FIN-XCHK-104",
        "metric": "transaction_count",
        "source_table": "dwd_transactions",
        "source_date_expr": "date(transaction_time)",
        "source_value_expr": "COUNT(*)",
        "target_table": "dws_daily_transaction_summary",
        "target_date_expr": "summary_date",
        "target_value_expr": "SUM(transaction_count)",
        "tolerance": COUNT_TOLERANCE,
    },
    {
        "rule_id": "FIN-XCHK-105",
        "metric": "total_amount",
        "source_table": "dwd_transactions",
        "source_date_expr": "date(transaction_time)",
        "source_value_expr": "ROUND(SUM(CAST(amount AS REAL)), 2)",
        "target_table": "ads_daily_transaction_summary",
        "target_date_expr": "report_date",
        "target_value_expr": "ROUND(SUM(total_amount), 2)",
        "tolerance": AMOUNT_TOLERANCE,
    },
    {
        "rule_id": "FIN-XCHK-106",
        "metric": "transaction_count",
        "source_table": "dwd_transactions",
        "source_date_expr": "date(transaction_time)",
        "source_value_expr": "COUNT(*)",
        "target_table": "ads_daily_transaction_summary",
        "target_date_expr": "report_date",
        "target_value_expr": "SUM(transaction_count)",
        "tolerance": COUNT_TOLERANCE,
    },
)

_RULES = {rule.rule_id: rule for rule in all_rules()}
_REASON_MAP = {
    "transaction_count": [
        "ETL 过滤条件不一致",
        "数据丢失或重复去重",
        "状态筛选规则不同",
    ],
    "total_amount": [
        "ETL 过滤条件不一致",
        "金额计算或四舍五入不一致",
        "交易状态筛选规则不同",
    ],
}


class ConsistencyChecker:
    name = "cross_layer_consistency_checker"

    def __init__(self, repository: FinanceRepository) -> None:
        self.repository = repository

    def run(
        self,
        *,
        as_of: datetime | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> ConsistencyReport:
        effective_as_of = self._normalize_as_of(as_of)
        start, end = self._resolve_range(date_from, date_to)
        checks: list[ConsistencyCheckResult] = []
        for spec in DAILY_CHECKS:
            checks.append(
                self._timed_check(
                    spec["rule_id"],
                    lambda spec=spec: self._check_daily(spec, start, end),
                )
            )
        checks.append(self._timed_check("FIN-XCHK-107", lambda: self._check_user_aggregates()))
        checks.append(self._timed_check("FIN-XCHK-108", lambda: self._check_partition_coverage(start, end)))

        passed = sum(1 for check in checks if check.status == "PASS")
        failed = sum(1 for check in checks if check.status == "FAIL")
        errored = sum(1 for check in checks if check.status == "ERROR")
        if errored == len(checks):
            status = "ERROR"
        elif failed:
            status = "FAIL"
        else:
            status = "PASS"
        return ConsistencyReport(
            as_of=effective_as_of,
            date_from=start,
            date_to=end,
            generated_at=datetime.now(timezone.utc),
            status=status,
            check_count=len(checks),
            passed_count=passed,
            failed_count=failed,
            error_count=errored,
            checks=checks,
        )

    def check_rule(
        self,
        rule_id: str,
        *,
        as_of: datetime | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> ConsistencyCheckResult:
        report = self.run(as_of=as_of, date_from=date_from, date_to=date_to)
        for check in report.checks:
            if check.rule_id == rule_id:
                return check
        raise KeyError(f"Unknown consistency rule: {rule_id}")

    # ----- individual checks ----------------------------------------------

    def _check_daily(
        self,
        spec: dict[str, Any],
        start: date,
        end: date,
    ) -> ConsistencyCheckResult:
        started = time.perf_counter()
        source_rows = self._daily_metric(
            spec["source_table"],
            spec["source_date_expr"],
            spec["source_value_expr"],
            start,
            end,
        )
        target_rows = self._daily_metric(
            spec["target_table"],
            spec["target_date_expr"],
            spec["target_value_expr"],
            start,
            end,
        )
        source_map = {(row["bucket"], row["currency"]): float(row["value"] or 0) for row in source_rows}
        target_map = {(row["bucket"], row["currency"]): float(row["value"] or 0) for row in target_rows}
        keys = sorted(set(source_map) | set(target_map))
        tolerance = float(spec["tolerance"])

        differences: list[ConsistencyDifference] = []
        for bucket, currency in keys:
            source_value = source_map.get((bucket, currency), 0.0)
            target_value = target_map.get((bucket, currency), 0.0)
            difference = round(source_value - target_value, 4)
            if abs(difference) <= tolerance:
                continue
            key = f"{bucket}|{currency}"
            reasons = self._reasons(
                metric=spec["metric"],
                source_value=source_value,
                target_value=target_value,
                source_present=(bucket, currency) in source_map,
                target_present=(bucket, currency) in target_map,
            )
            differences.append(
                ConsistencyDifference(
                    dimension="summary_date|currency",
                    key=key,
                    metric=spec["metric"],
                    source_value=round(source_value, 2),
                    target_value=round(target_value, 2),
                    difference=difference,
                    tolerance=tolerance,
                    reason_candidates=reasons,
                )
            )

        source_total = round(sum(source_map.values()), 2)
        target_total = round(sum(target_map.values()), 2)
        metric_comparison = MetricComparison(
            metric=spec["metric"],
            source_table=spec["source_table"],
            target_table=spec["target_table"],
            source_value=source_total,
            target_value=target_total,
            difference=round(source_total - target_total, 4),
            tolerance=tolerance,
            passed=not differences,
        )
        rule = _RULES.get(spec["rule_id"])
        return self._result(
            rule_id=spec["rule_id"],
            rule_name=rule.rule_name if rule else spec["rule_id"],
            source_table=spec["source_table"],
            target_table=spec["target_table"],
            compared_rows=len(keys),
            differences=differences,
            metrics=[metric_comparison],
            evidence={
                "metric": spec["metric"],
                "date_from": start.isoformat(),
                "date_to": end.isoformat(),
                "failed_keys": [difference.key for difference in differences],
                "sample_differences": [difference.model_dump(mode="json") for difference in differences[:5]],
                "source_total": source_total,
                "target_total": target_total,
            },
            started=started,
        )

    def _check_user_aggregates(self) -> ConsistencyCheckResult:
        started = time.perf_counter()
        source_rows = self.repository.query(
            """
            SELECT
                user_id AS bucket,
                COUNT(*) AS transaction_count,
                ROUND(SUM(CAST(amount AS REAL)), 2) AS total_amount
            FROM dwd_transactions
            WHERE user_id IS NOT NULL
            GROUP BY user_id
            """
        )
        target_rows = self.repository.query("SELECT user_id AS bucket, transaction_count, total_amount FROM ads_user_transaction_stats")
        source_map = {
            row["bucket"]: (float(row["transaction_count"] or 0), float(row["total_amount"] or 0))
            for row in source_rows
        }
        target_map = {
            row["bucket"]: (float(row["transaction_count"] or 0), float(row["total_amount"] or 0))
            for row in target_rows
        }
        keys = sorted(set(source_map) | set(target_map))
        differences: list[ConsistencyDifference] = []
        for user_id in keys:
            source_count, source_amount = source_map.get(user_id, (0.0, 0.0))
            target_count, target_amount = target_map.get(user_id, (0.0, 0.0))
            for metric, source_value, target_value, tolerance in (
                ("transaction_count", source_count, target_count, COUNT_TOLERANCE),
                ("total_amount", source_amount, target_amount, AMOUNT_TOLERANCE),
            ):
                difference = round(source_value - target_value, 4)
                if abs(difference) <= tolerance:
                    continue
                differences.append(
                    ConsistencyDifference(
                        dimension="user_id",
                        key=user_id,
                        metric=metric,
                        source_value=round(source_value, 2),
                        target_value=round(target_value, 2),
                        difference=difference,
                        tolerance=float(tolerance),
                        reason_candidates=self._reasons(
                            metric=metric,
                            source_value=source_value,
                            target_value=target_value,
                            source_present=user_id in source_map,
                            target_present=user_id in target_map,
                        )
                        + ["用户维度关联丢失"],
                    )
                )

        source_count_total = sum(value[0] for value in source_map.values())
        target_count_total = sum(value[0] for value in target_map.values())
        source_amount_total = round(sum(value[1] for value in source_map.values()), 2)
        target_amount_total = round(sum(value[1] for value in target_map.values()), 2)
        rule = _RULES.get("FIN-XCHK-107")
        return self._result(
            rule_id="FIN-XCHK-107",
            rule_name=rule.rule_name if rule else "FIN-XCHK-107",
            source_table="dwd_transactions",
            target_table="ads_user_transaction_stats",
            compared_rows=len(keys),
            differences=differences,
            metrics=[
                MetricComparison(
                    metric="transaction_count",
                    source_table="dwd_transactions",
                    target_table="ads_user_transaction_stats",
                    source_value=source_count_total,
                    target_value=target_count_total,
                    difference=round(source_count_total - target_count_total, 4),
                    tolerance=float(COUNT_TOLERANCE),
                    passed=not any(difference.metric == "transaction_count" for difference in differences),
                ),
                MetricComparison(
                    metric="total_amount",
                    source_table="dwd_transactions",
                    target_table="ads_user_transaction_stats",
                    source_value=source_amount_total,
                    target_value=target_amount_total,
                    difference=round(source_amount_total - target_amount_total, 4),
                    tolerance=AMOUNT_TOLERANCE,
                    passed=not any(difference.metric == "total_amount" for difference in differences),
                ),
            ],
            evidence={
                "scope": "lifetime_user_aggregates",
                "failed_keys": sorted({difference.key for difference in differences}),
                "sample_differences": [difference.model_dump(mode="json") for difference in differences[:5]],
                "source_user_count": len(source_map),
                "target_user_count": len(target_map),
            },
            started=started,
        )

    def _check_partition_coverage(self, start: date, end: date) -> ConsistencyCheckResult:
        started = time.perf_counter()
        source_rows = self.repository.query(
            "SELECT DISTINCT summary_date AS bucket FROM dws_daily_transaction_summary WHERE summary_date BETWEEN :date_from AND :date_to ORDER BY summary_date",
            {"date_from": start.isoformat(), "date_to": end.isoformat()},
        )
        target_rows = self.repository.query(
            "SELECT DISTINCT report_date AS bucket FROM ads_daily_transaction_summary WHERE report_date BETWEEN :date_from AND :date_to ORDER BY report_date",
            {"date_from": start.isoformat(), "date_to": end.isoformat()},
        )
        source_dates = [row["bucket"] for row in source_rows]
        target_dates = [row["bucket"] for row in target_rows]
        missing = sorted(set(source_dates) - set(target_dates))
        extra = sorted(set(target_dates) - set(source_dates))
        keys = sorted(set(missing) | set(extra))
        differences = [
            ConsistencyDifference(
                dimension="summary_date",
                key=key,
                metric="partition_present",
                source_value=1.0 if key in source_dates else 0.0,
                target_value=1.0 if key in target_dates else 0.0,
                difference=1.0 if key in missing else -1.0,
                tolerance=0.0,
                reason_candidates=["ADS 分区遗漏", "ETL 调度失败", "分区发布失败"],
            )
            for key in keys
        ]
        rule = _RULES.get("FIN-XCHK-108")
        return self._result(
            rule_id="FIN-XCHK-108",
            rule_name=rule.rule_name if rule else "FIN-XCHK-108",
            source_table="dws_daily_transaction_summary",
            target_table="ads_daily_transaction_summary",
            compared_rows=len(source_dates),
            differences=differences,
            metrics=[
                MetricComparison(
                    metric="published_partitions",
                    source_table="dws_daily_transaction_summary",
                    target_table="ads_daily_transaction_summary",
                    source_value=float(len(source_dates)),
                    target_value=float(len(target_dates)),
                    difference=float(len(source_dates) - len(target_dates)),
                    tolerance=0.0,
                    passed=not differences,
                )
            ],
            evidence={
                "date_from": start.isoformat(),
                "date_to": end.isoformat(),
                "failed_keys": keys,
                "missing_dates": missing,
                "extra_dates": extra,
            },
            started=started,
        )

    # ----- helpers ---------------------------------------------------------

    def _daily_metric(
        self,
        table: str,
        date_expr: str,
        value_expr: str,
        start: date,
        end: date,
    ) -> list[dict[str, Any]]:
        sql = f"""
            SELECT
                {date_expr} AS bucket,
                currency,
                {value_expr} AS value
            FROM "{table}"
            WHERE {date_expr} BETWEEN :date_from AND :date_to
            GROUP BY {date_expr}, currency
            ORDER BY bucket, currency
        """
        return self.repository.query(
            sql,
            {"date_from": start.isoformat(), "date_to": end.isoformat()},
        )

    def _result(
        self,
        *,
        rule_id: str,
        rule_name: str,
        source_table: str,
        target_table: str,
        compared_rows: int,
        differences: list[ConsistencyDifference],
        metrics: list[MetricComparison],
        evidence: dict[str, Any],
        started: float,
    ) -> ConsistencyCheckResult:
        return ConsistencyCheckResult(
            rule_id=rule_id,
            rule_name=rule_name,
            status="FAIL" if differences else "PASS",
            source_layer=TABLES[source_table].layer,
            source_table=source_table,
            target_layer=TABLES[target_table].layer,
            target_table=target_table,
            compared_rows=compared_rows,
            difference_count=len(differences),
            metrics=metrics,
            differences=differences,
            evidence=evidence,
            lineage_paths=lineage_paths(source_table, target_table),
            duration_ms=max(0, int((time.perf_counter() - started) * 1000)),
        )

    def _timed_check(self, rule_id: str, check: Any) -> ConsistencyCheckResult:
        try:
            return check()
        except Exception as exc:  # noqa: BLE001 - surfaces as a check error
            rule = _RULES.get(rule_id)
            threshold = rule.threshold if rule else {}
            source_table = threshold.get("source_table", "ods_transactions")
            target_table = threshold.get("target_table", "ads_daily_transaction_summary")
            return ConsistencyCheckResult(
                rule_id=rule_id,
                rule_name=rule.rule_name if rule else rule_id,
                status="ERROR",
                source_layer=TABLES[source_table].layer,
                source_table=source_table,
                target_layer=TABLES[target_table].layer,
                target_table=target_table,
                compared_rows=0,
                difference_count=0,
                evidence={"error": f"{exc.__class__.__name__}: {exc}"},
                lineage_paths=lineage_paths(source_table, target_table),
                error=f"{exc.__class__.__name__}: {exc}",
            )

    def _reasons(
        self,
        *,
        metric: str,
        source_value: float,
        target_value: float,
        source_present: bool,
        target_present: bool,
    ) -> list[str]:
        reasons: list[str] = []
        if source_present and not target_present:
            reasons.extend(["下游分区遗漏", "ETL 调度失败", "分区发布失败"])
        elif target_present and not source_present:
            reasons.extend(["下游重复写入", "聚合范围过大"])
        elif source_value > target_value:
            reasons.extend(_REASON_MAP.get(metric, ["ETL 过滤条件不一致"]))
            reasons.append("数据丢失")
        elif target_value > source_value:
            reasons.extend(["重复写入", "聚合范围过大"])
        return list(dict.fromkeys(reasons))[:4]

    def _resolve_range(self, date_from: date | None, date_to: date | None) -> tuple[date, date]:
        if date_from and date_to:
            if date_from > date_to:
                raise ValueError("date_from must be on or before date_to")
            return date_from, date_to
        row = self.repository.query(
            """
            SELECT
                MIN(date(transaction_time)) AS min_date,
                MAX(date(transaction_time)) AS max_date
            FROM dwd_transactions
            WHERE transaction_time IS NOT NULL
            """
        )
        if not row or row[0]["min_date"] is None:
            fallback = FIN_AS_OF.date()
            return date_from or fallback, date_to or fallback
        start = date.fromisoformat(row[0]["min_date"])
        end = date.fromisoformat(row[0]["max_date"])
        return date_from or start, date_to or end

    @staticmethod
    def _normalize_as_of(as_of: datetime | None) -> datetime:
        value = as_of or FIN_AS_OF
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
