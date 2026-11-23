"""Read-only tool implementations exposed to the financial quality agent."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pandas as pd

from app.consistency_checker import ConsistencyChecker
from app.financial_checks import FinancialQualityEngine
from app.financial_data import FIN_AS_OF, TABLES, FinanceRepository
from app.financial_profiler import FinancialProfiler
from app.models import AgentSuggestion, QualityRunResult, RuleType, Severity
from app.quality_rules import get_rule
from app.quarantine import QuarantineService

TOOL_NAMES = (
    "get_table_schema",
    "profile_dataset",
    "run_quality_checks",
    "compare_table_counts",
    "detect_data_drift",
    "analyze_failed_records",
    "generate_quality_report",
    "suggest_data_fix",
)

DATE_EXPRESSIONS = {
    "ods_transactions": "date(transaction_time)",
    "dwd_transactions": "date(transaction_time)",
    "dws_daily_transaction_summary": "summary_date",
    "ads_daily_transaction_summary": "report_date",
}

FIX_GUIDES: dict[RuleType, tuple[list[str], list[str]]] = {
    RuleType.schema: (
        ["上游字段缺失或表结构变更未同步", "ETL 建表/映射未覆盖新增列"],
        ["更新数据契约与建表脚本", "补齐字段映射并重跑上游分区", "在发布前执行 schema 回归"],
    ),
    RuleType.unique: (
        ["重复消费或重放导致重复写入", "缺少幂等 merge 逻辑"],
        ["按业务主键去重并保留最新版本", "增加唯一约束/幂等写入", "重跑受影响分区并复核计数"],
    ),
    RuleType.not_null: (
        ["上游接口返回空值", "ETL 默认值或关联逻辑缺失"],
        ["定位空值产生链路", "补充默认值或非空校验", "回刷问题分区"],
    ),
    RuleType.range: (
        ["退款/冲正未单独建模", "金额计算或单位转换错误"],
        ["区分退款事件与正向交易", "增加金额上下限校验", "复核异常金额来源"],
    ),
    RuleType.enum: (
        ["上游新增状态未同步枚举", "历史脏数据未映射"],
        ["补齐枚举映射", "对非法值做拒绝或隔离", "重跑规则验证"],
    ),
    RuleType.foreign_key: (
        ["维表加载延迟或分区缺失", "关联键格式不一致"],
        ["核对维表分区与主键", "统一关联键格式", "对悬空记录做延迟重试或隔离"],
    ),
    RuleType.freshness: (
        ["调度失败或上游抽取延迟", "分区发布失败"],
        ["检查调度与上游任务", "补跑延迟分区", "恢复后重跑新鲜度规则"],
    ),
    RuleType.volume: (
        ["分区遗漏或过滤条件错误", "上游数据量真实下降"],
        ["对比上游与历史分区行数", "检查 ETL 过滤条件", "补跑缺失分区"],
    ),
    RuleType.scd2: (
        ["SCD2 merge 未关闭旧版本", "有效期边界计算错误"],
        ["关闭旧版本并保证单一 current", "修正 valid_from/valid_to", "重跑 SCD2 校验"],
    ),
    RuleType.cross_table: (
        ["ETL 过滤条件或状态口径不一致", "分区遗漏或重复写入", "金额聚合/去重逻辑错误"],
        ["对比源表与目标表的分区、状态分布", "统一过滤条件与聚合口径", "补跑缺失分区并复核差异"],
    ),
}


class FinancialToolbox:
    def __init__(self, repository: FinanceRepository) -> None:
        self.repository = repository
        self.engine = FinancialQualityEngine(repository)

    # ----- schemas ---------------------------------------------------------

    @staticmethod
    def schemas() -> list[dict[str, Any]]:
        return [
            _schema("get_table_schema", "Return table schema, layer, primary key, and row count.", {"table": {"type": "string"}}, ["table"]),
            _schema("profile_dataset", "Profile missingness, uniqueness, distributions, and numeric stats for a table.", {"table": {"type": "string"}}, ["table"]),
            _schema(
                "run_quality_checks",
                "Run deterministic finance quality rules and persist the run. Returns run_id, score, failed rules, and counts.",
                {
                    "tables": {"type": "array", "items": {"type": "string"}, "maxItems": 10},
                    "rule_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 30},
                    "as_of": {"type": "string", "description": "ISO-8601 timestamp; defaults to the demo as_of."},
                },
            ),
            _schema(
                "compare_table_counts",
                "Compare total or date-filtered row counts between two finance tables.",
                {
                    "source_table": {"type": "string"},
                    "target_table": {"type": "string"},
                    "date": {"type": "string", "description": "Optional YYYY-MM-DD filter."},
                },
                ["source_table", "target_table"],
            ),
            _schema(
                "detect_data_drift",
                "Compare a column distribution between a trailing baseline window and the latest window.",
                {
                    "table": {"type": "string"},
                    "column": {"type": "string"},
                    "baseline_days": {"type": "integer", "minimum": 1, "maximum": 30},
                    "current_days": {"type": "integer", "minimum": 1, "maximum": 30},
                },
                ["table", "column"],
            ),
            _schema(
                "analyze_failed_records",
                "Group persisted quarantine records by rule/table/severity and return bounded samples.",
                {
                    "run_id": {"type": "string"},
                    "rule_id": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                },
            ),
            _schema("generate_quality_report", "Load and summarize a persisted quality run, consistency report, and failed rules.", {"run_id": {"type": "string"}}),
            _schema(
                "suggest_data_fix",
                "Return read-only remediation suggestions for a rule. Never executes changes.",
                {"rule_id": {"type": "string"}, "run_id": {"type": "string"}},
                ["rule_id"],
            ),
        ]

    # ----- dispatch --------------------------------------------------------

    def dispatch(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool_name not in TOOL_NAMES:
            return {"error": f"unknown tool: {tool_name}"}
        try:
            if tool_name == "get_table_schema":
                return self._get_table_schema(arguments)
            if tool_name == "profile_dataset":
                return self._profile_dataset(arguments)
            if tool_name == "run_quality_checks":
                return self._run_quality_checks(arguments)
            if tool_name == "compare_table_counts":
                return self._compare_table_counts(arguments)
            if tool_name == "detect_data_drift":
                return self._detect_data_drift(arguments)
            if tool_name == "analyze_failed_records":
                return self._analyze_failed_records(arguments)
            if tool_name == "generate_quality_report":
                return self._generate_quality_report(arguments)
            if tool_name == "suggest_data_fix":
                return self._suggest_data_fix(arguments)
        except (KeyError, ValueError, TypeError) as exc:
            return {"error": f"{exc.__class__.__name__}: {exc}"}
        return {"error": f"unhandled tool: {tool_name}"}

    # ----- tools -----------------------------------------------------------

    def _get_table_schema(self, arguments: dict[str, Any]) -> dict[str, Any]:
        table = _required_str(arguments, "table")
        return self.repository.get_table_schema(table).model_dump(mode="json")

    def _profile_dataset(self, arguments: dict[str, Any]) -> dict[str, Any]:
        table = _required_str(arguments, "table")
        return FinancialProfiler(self.repository).profile(table).model_dump(mode="json")

    def _run_quality_checks(self, arguments: dict[str, Any]) -> dict[str, Any]:
        tables = _optional_str_list(arguments, "tables")
        rule_ids = _optional_str_list(arguments, "rule_ids")
        as_of = _parse_as_of(arguments.get("as_of"))
        run = self.engine.run(tables=tables, rule_ids=rule_ids, as_of=as_of, trigger="api")
        stored = self.repository.persist_quality_run(run)
        return {
            "run_id": stored.run_id,
            "status": stored.status,
            "quality_score": stored.quality_score,
            "total_rules": stored.total_rules,
            "passed_rules": stored.passed_rules,
            "failed_rules": stored.failed_rules,
            "skipped_rules": stored.skipped_rules,
            "error_rules": stored.error_rules,
            "abnormal_record_count": stored.abnormal_record_count,
            "quarantine_record_count": stored.quarantine_record_count,
            "layer_scores": stored.layer_scores,
            "failed_rule_ids": [result.rule_id for result in stored.results if result.status == "FAIL"],
            "top_failed_rules": [
                {
                    "rule_id": result.rule_id,
                    "rule_name": result.rule_name,
                    "severity": result.severity.value,
                    "failed_count": result.failed_count,
                    "failed_keys": result.failed_record_keys[:5],
                }
                for result in sorted(
                    (result for result in stored.results if result.status == "FAIL"),
                    key=lambda result: (_severity_weight(result.severity), result.failed_count),
                    reverse=True,
                )[:5]
            ],
        }

    def _compare_table_counts(self, arguments: dict[str, Any]) -> dict[str, Any]:
        source = _required_str(arguments, "source_table")
        target = _required_str(arguments, "target_table")
        _require_table(source)
        _require_table(target)
        date_value = arguments.get("date")
        params: dict[str, Any] = {}
        source_where = ""
        target_where = ""
        if date_value:
            source_date = DATE_EXPRESSIONS.get(source)
            target_date = DATE_EXPRESSIONS.get(target)
            if not source_date or not target_date:
                raise ValueError("Both tables need a known date column for a date-filtered comparison")
            source_where = f"WHERE {source_date} = :date"
            target_where = f"WHERE {target_date} = :date"
            params["date"] = str(date_value)
        source_count = int(self.repository.query(f'SELECT COUNT(*) AS c FROM "{source}" {source_where}', params)[0]["c"])
        target_count = int(self.repository.query(f'SELECT COUNT(*) AS c FROM "{target}" {target_where}', params)[0]["c"])
        difference = source_count - target_count
        return {
            "source_table": source,
            "target_table": target,
            "date": date_value,
            "source_count": source_count,
            "target_count": target_count,
            "difference": difference,
            "relative_difference": round(difference / source_count, 4) if source_count else None,
            "status": "MATCH" if difference == 0 else "MISMATCH",
        }

    def _detect_data_drift(self, arguments: dict[str, Any]) -> dict[str, Any]:
        table = _required_str(arguments, "table")
        column = _required_str(arguments, "column")
        _require_table(table)
        if column not in self.repository.actual_columns(table):
            raise ValueError(f"Unknown column {column} on {table}")
        date_expr = DATE_EXPRESSIONS.get(table)
        if not date_expr:
            raise ValueError(f"Table {table} has no supported date column for drift detection")

        baseline_days = _bounded_int(arguments.get("baseline_days"), default=7, minimum=1, maximum=30)
        current_days = _bounded_int(arguments.get("current_days"), default=1, minimum=1, maximum=30)
        max_date_row = self.repository.query(f'SELECT MAX({date_expr}) AS max_date FROM "{table}"')
        max_date = max_date_row[0]["max_date"] if max_date_row else None
        if not max_date:
            raise ValueError(f"Table {table} has no dated rows")

        current_end = datetime.fromisoformat(str(max_date)).date()
        current_start = current_end.fromordinal(current_end.toordinal() - current_days + 1)
        baseline_end = current_start.fromordinal(current_start.toordinal() - 1)
        baseline_start = baseline_end.fromordinal(baseline_end.toordinal() - baseline_days + 1)
        rows = self.repository.query(
            f"""
            SELECT {date_expr} AS day, "{column}" AS value
            FROM "{table}"
            WHERE {date_expr} BETWEEN :baseline_start AND :current_end
            """,
            {
                "baseline_start": baseline_start.isoformat(),
                "current_end": current_end.isoformat(),
            },
        )
        frame = pd.DataFrame(rows)
        if frame.empty:
            raise ValueError("No rows available in the drift window")
        frame["baseline"] = frame["day"] < current_start.isoformat()
        baseline = frame.loc[frame["baseline"], "value"]
        current = frame.loc[~frame["baseline"], "value"]
        meta = TABLES[table]
        if column in meta.numeric_columns:
            result = _numeric_drift(baseline, current)
        else:
            result = _categorical_drift(baseline, current)
        return {
            "table": table,
            "column": column,
            "baseline_from": baseline_start.isoformat(),
            "baseline_to": baseline_end.isoformat(),
            "current_from": current_start.isoformat(),
            "current_to": current_end.isoformat(),
            "baseline_rows": int(len(baseline)),
            "current_rows": int(len(current)),
            **result,
        }

    def _analyze_failed_records(self, arguments: dict[str, Any]) -> dict[str, Any]:
        run_id = arguments.get("run_id")
        rule_id = arguments.get("rule_id")
        limit = _bounded_int(arguments.get("limit"), default=5, minimum=1, maximum=50)
        if not run_id:
            summaries = self.repository.list_quality_runs(limit=1)
            if not summaries:
                raise ValueError("No persisted quality run is available")
            run_id = summaries[0].run_id
        run = self.repository.get_quality_run(str(run_id))
        if run is None:
            raise ValueError(f"Quality run not found: {run_id}")
        total, records = QuarantineService(self.repository).list_records(
            run_id=run.run_id,
            rule_id=str(rule_id) if rule_id else None,
            limit=500,
        )
        groups: dict[tuple[str, str, str], dict[str, Any]] = {}
        for record in records:
            key = (record.rule_id, record.table_name, record.severity.value)
            group = groups.setdefault(
                key,
                {
                    "rule_id": record.rule_id,
                    "table_name": record.table_name,
                    "severity": record.severity.value,
                    "count": 0,
                    "reason_examples": [],
                },
            )
            group["count"] += 1
            if len(group["reason_examples"]) < 3:
                group["reason_examples"].append(record.reason)
        samples = [
            {
                "rule_id": record.rule_id,
                "table_name": record.table_name,
                "record_key": record.record_key,
                "severity": record.severity.value,
                "reason": record.reason,
                "record_preview": _preview_record(record.record),
            }
            for record in records[:limit]
        ]
        unquarantined = [
            result.rule_id
            for result in run.results
            if result.status == "FAIL" and not result.failed_record_keys
        ]
        return {
            "run_id": run.run_id,
            "quality_status": run.status,
            "quality_score": run.quality_score,
            "total_quarantine_records": total,
            "group_count": len(groups),
            "groups": sorted(groups.values(), key=lambda group: (-group["count"], group["rule_id"]))[:20],
            "samples": samples,
            "unquarantined_failed_rules": unquarantined,
        }

    def _generate_quality_report(self, arguments: dict[str, Any]) -> dict[str, Any]:
        run_id = arguments.get("run_id")
        if run_id:
            run = self.repository.get_quality_run(str(run_id))
            if run is None:
                raise ValueError(f"Quality run not found: {run_id}")
        else:
            run = self.repository.persist_quality_run(
                self.engine.run(trigger="api")
            )
        consistency = ConsistencyChecker(self.repository).run(as_of=run.as_of)
        failed_rules = [
            {
                "rule_id": result.rule_id,
                "rule_name": result.rule_name,
                "rule_type": result.rule_type.value,
                "severity": result.severity.value,
                "failed_count": result.failed_count,
                "failed_keys": result.failed_record_keys[:10],
                "evidence": _preview_evidence(result.evidence),
            }
            for result in run.results
            if result.status == "FAIL"
        ]
        return {
            "run": run.model_dump(mode="json"),
            "failed_rules": failed_rules,
            "consistency_summary": {
                "status": consistency.status,
                "check_count": consistency.check_count,
                "passed_count": consistency.passed_count,
                "failed_count": consistency.failed_count,
                "failed_rule_ids": [check.rule_id for check in consistency.checks if check.status == "FAIL"],
                "checks": [
                    {
                        "rule_id": check.rule_id,
                        "status": check.status,
                        "difference_count": check.difference_count,
                        "failed_keys": check.evidence.get("failed_keys", [])[:10],
                    }
                    for check in consistency.checks
                ],
            },
            "quarantine_record_count": run.quarantine_record_count,
            "citations": [run.run_id, *[result.rule_id for result in run.results if result.status == "FAIL"]],
        }

    def _suggest_data_fix(self, arguments: dict[str, Any]) -> dict[str, Any]:
        rule_id = _required_str(arguments, "rule_id")
        rule = get_rule(rule_id)
        if rule is None:
            raise ValueError(f"Unknown rule: {rule_id}")
        run_id = arguments.get("run_id")
        run: QualityRunResult | None = self.repository.get_quality_run(str(run_id)) if run_id else None
        result = next((item for item in run.results if item.rule_id == rule_id), None) if run else None
        causes, actions = FIX_GUIDES.get(rule.rule_type, ([], []))
        evidence_causes: list[str] = []
        evidence_keys: list[str] = []
        if result is not None:
            evidence_keys = result.failed_record_keys[:10]
            for difference in result.evidence.get("sample_differences", [])[:3]:
                for reason in difference.get("reason_candidates", []):
                    if reason not in evidence_causes:
                        evidence_causes.append(str(reason))
        suggestion = AgentSuggestion(
            rule_id=rule.rule_id,
            title=rule.rule_name,
            read_only=True,
            root_cause_candidates=list(dict.fromkeys([*evidence_causes, *causes]))[:5],
            suggested_actions=[
                *actions,
                "修复后重跑 run_quality_checks 并确认该规则通过",
            ][:5],
            verification_steps=[
                "对比修复前后的 rule_result 与 quarantine_records",
                "确认同一 as_of 下 quality_score 提升且无新增失败规则",
            ],
            evidence_keys=evidence_keys,
        )
        payload = suggestion.model_dump(mode="json")
        payload["forbidden"] = [
            "No automatic UPDATE/DELETE against business tables",
            "No write endpoint is exposed by the agent",
        ]
        payload["rule_type"] = rule.rule_type.value
        payload["severity"] = rule.severity.value
        payload["run_id"] = run.run_id if run else None
        return payload


def _schema(name: str, description: str, properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required or [],
                "additionalProperties": False,
            },
        },
    }


def _required_str(arguments: dict[str, Any], key: str) -> str:
    value = arguments.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be a non-empty string")
    return value.strip()


def _optional_str_list(arguments: dict[str, Any], key: str) -> list[str] | None:
    value = arguments.get(key)
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{key} must be a list of strings")
    return [item.strip() for item in value if item.strip()]


def _bounded_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
    if value is None:
        return default
    if not isinstance(value, int):
        raise ValueError("expected an integer")
    return max(minimum, min(value, maximum))


def _parse_as_of(value: Any) -> datetime:
    if value is None:
        return FIN_AS_OF
    if not isinstance(value, str):
        raise ValueError("as_of must be an ISO string")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _require_table(table: str) -> None:
    if table not in TABLES:
        raise ValueError(f"Unknown finance table: {table}")


def _severity_weight(severity: Severity) -> int:
    return {
        Severity.critical: 4,
        Severity.high: 3,
        Severity.medium: 2,
        Severity.low: 1,
    }[severity]


def _numeric_drift(baseline: pd.Series, current: pd.Series) -> dict[str, Any]:
    baseline_numeric = pd.to_numeric(baseline, errors="coerce")
    current_numeric = pd.to_numeric(current, errors="coerce")
    baseline_mean = float(baseline_numeric.mean()) if baseline_numeric.notna().any() else 0.0
    current_mean = float(current_numeric.mean()) if current_numeric.notna().any() else 0.0
    mean_change = abs(current_mean - baseline_mean) / max(abs(baseline_mean), 1e-9)
    baseline_missing = float(baseline.isna().mean()) if len(baseline) else 0.0
    current_missing = float(current.isna().mean()) if len(current) else 0.0
    missing_change = abs(current_missing - baseline_missing)
    score = round(max(mean_change, missing_change), 4)
    return {
        "kind": "numeric",
        "baseline": {
            "count": int(baseline_numeric.notna().sum()),
            "missing_rate": round(baseline_missing, 4),
            "mean": round(baseline_mean, 4),
            "median": round(float(baseline_numeric.median()), 4) if baseline_numeric.notna().any() else None,
            "std": round(float(baseline_numeric.std(ddof=0)), 4) if baseline_numeric.notna().any() else None,
        },
        "current": {
            "count": int(current_numeric.notna().sum()),
            "missing_rate": round(current_missing, 4),
            "mean": round(current_mean, 4),
            "median": round(float(current_numeric.median()), 4) if current_numeric.notna().any() else None,
            "std": round(float(current_numeric.std(ddof=0)), 4) if current_numeric.notna().any() else None,
        },
        "drift_score": score,
        "thresholds": {"drift_score": 0.3},
        "status": "DRIFT" if score > 0.3 else "STABLE",
    }


def _categorical_drift(baseline: pd.Series, current: pd.Series) -> dict[str, Any]:
    baseline_dist = baseline.fillna("<NULL>").astype(str).value_counts(normalize=True)
    current_dist = current.fillna("<NULL>").astype(str).value_counts(normalize=True)
    keys = set(baseline_dist.index) | set(current_dist.index)
    tvd = 0.5 * sum(
        abs(float(baseline_dist.get(key, 0.0)) - float(current_dist.get(key, 0.0)))
        for key in keys
    )
    score = round(float(tvd), 4)
    return {
        "kind": "categorical",
        "baseline": {str(key): round(float(value), 4) for key, value in baseline_dist.head(10).items()},
        "current": {str(key): round(float(value), 4) for key, value in current_dist.head(10).items()},
        "drift_score": score,
        "thresholds": {"total_variation_distance": 0.2},
        "status": "DRIFT" if score > 0.2 else "STABLE",
    }


def _preview_evidence(evidence: dict[str, Any]) -> dict[str, Any]:
    preview = {}
    for key, value in list(evidence.items())[:8]:
        if isinstance(value, list):
            preview[key] = value[:3]
        elif isinstance(value, dict):
            preview[key] = {inner_key: value[inner_key] for inner_key in list(value)[:5]}
        else:
            preview[key] = value
    return preview


def _preview_record(record: dict[str, Any]) -> dict[str, Any]:
    if "records" in record and isinstance(record["records"], list):
        return {"record_count": len(record["records"]), "sample_keys": list(record["records"][0].keys())[:8] if record["records"] else []}
    preview = {}
    for key, value in list(record.items())[:8]:
        text = str(value)
        preview[key] = text[:120] + ("..." if len(text) > 120 else "")
    return preview
