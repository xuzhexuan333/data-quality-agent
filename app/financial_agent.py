"""Financial quality agent: deterministic fallback, LLM tool loop, and verification."""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.consistency_checker import ConsistencyChecker
from app.financial_data import FIN_AS_OF, FinanceRepository
from app.financial_toolbox import FinancialToolbox
from app.llm import LLMDataQualityAdvisor
from app.models import (
    AgentSuggestion,
    AgentToolCall,
    AgentVerification,
    ConsistencyReport,
    FinancialAgentReport,
    QualityRunResult,
    Severity,
    VerificationIssue,
)

SEVERITY_WEIGHTS = {
    Severity.critical: 4,
    Severity.high: 3,
    Severity.medium: 2,
    Severity.low: 1,
}
RULE_ID_PATTERN = re.compile(r"FIN-[A-Z]+-\d+")


class FinancialReportVerifier:
    name = "financial_report_verifier"

    def verify(
        self,
        *,
        quality_run: QualityRunResult | None,
        consistency: ConsistencyReport | None,
        suggestions: list[AgentSuggestion],
        final_answer: str,
        citations: list[str],
        tool_calls: list[AgentToolCall],
    ) -> AgentVerification:
        issues: list[VerificationIssue] = []
        known_rules: set[str] = set()
        known_runs: set[str] = set()
        if quality_run is not None:
            known_runs.add(quality_run.run_id)
            known_rules.update(result.rule_id for result in quality_run.results)
        if consistency is not None:
            known_rules.update(check.rule_id for check in consistency.checks)

        if quality_run is None:
            issues.append(
                VerificationIssue(
                    code="missing_quality_run",
                    severity="HIGH",
                    message="Agent report has no attached deterministic quality run.",
                )
            )

        for citation in citations:
            if citation not in known_rules and citation not in known_runs:
                issues.append(
                    VerificationIssue(
                        code="unknown_citation",
                        severity="HIGH",
                        message=f"Agent citation is not backed by a rule or run: {citation}",
                    )
                )

        for mentioned in sorted(set(RULE_ID_PATTERN.findall(final_answer))):
            if mentioned not in known_rules:
                issues.append(
                    VerificationIssue(
                        code="unsupported_rule_claim",
                        severity="HIGH",
                        message=f"Final answer references an unknown rule: {mentioned}",
                    )
                )

        for suggestion in suggestions:
            if not suggestion.read_only:
                issues.append(
                    VerificationIssue(
                        code="non_read_only_suggestion",
                        severity="HIGH",
                        message=f"Suggestion for {suggestion.rule_id} is not read-only.",
                    )
                )

        tool_names = {call.tool_name for call in tool_calls}
        for required in ("run_quality_checks", "generate_quality_report"):
            if required not in tool_names:
                issues.append(
                    VerificationIssue(
                        code="missing_required_tool",
                        severity="MEDIUM",
                        message=f"Agent did not call required tool: {required}",
                    )
                )

        return AgentVerification(
            passed=not any(issue.severity == "HIGH" for issue in issues),
            issue_count=len(issues),
            issues=issues,
            checked_rules=[
                "quality_run_attached",
                "citations_resolvable",
                "final_answer_rules_known",
                "suggestions_read_only",
                "required_tools_called",
            ],
        )


class FinancialAgent:
    name = "financial_quality_agent"
    prompt_version = "finance-agent-v1"
    max_rounds = 8
    max_tool_calls = 12

    def __init__(self, advisor: LLMDataQualityAdvisor | None = None) -> None:
        self.advisor = advisor or LLMDataQualityAdvisor()

    @property
    def enabled(self) -> bool:
        return bool(getattr(self.advisor, "enabled", False))

    def run(
        self,
        question: str,
        repository: FinanceRepository,
        *,
        tables: list[str] | None = None,
        run_id: str | None = None,
        as_of: datetime | None = None,
    ) -> FinancialAgentReport:
        started = time.monotonic()
        effective_as_of = _normalize_as_of(as_of)
        if not self.enabled:
            return self._deterministic(
                question=question,
                repository=repository,
                tables=tables,
                run_id=run_id,
                as_of=effective_as_of,
                started=started,
                fallback_status="llm_disabled",
                error=None,
            )
        try:
            return self._llm_run(
                question=question,
                repository=repository,
                tables=tables,
                run_id=run_id,
                as_of=effective_as_of,
                started=started,
            )
        except Exception as exc:  # noqa: BLE001 - agent must degrade safely
            return self._deterministic(
                question=question,
                repository=repository,
                tables=tables,
                run_id=run_id,
                as_of=effective_as_of,
                started=started,
                fallback_status="llm_error",
                error=f"{exc.__class__.__name__}: {exc}",
            )

    # ----- deterministic mode ---------------------------------------------

    def _deterministic(
        self,
        *,
        question: str,
        repository: FinanceRepository,
        tables: list[str] | None,
        run_id: str | None,
        as_of: datetime,
        started: float,
        fallback_status: str,
        error: str | None,
    ) -> FinancialAgentReport:
        toolbox = FinancialToolbox(repository)
        calls: list[AgentToolCall] = []
        if run_id:
            quality_run = repository.get_quality_run(run_id)
            if quality_run is None:
                raise ValueError(f"Quality run not found: {run_id}")
        else:
            result = self._call_tool(
                toolbox,
                calls,
                "run_quality_checks",
                {"tables": tables, "as_of": as_of.isoformat()},
            )
            quality_run = self._run_from_tool_result(repository, result)
        if quality_run is None:
            raise RuntimeError("Deterministic quality run could not be created")

        self._call_tool(toolbox, calls, "analyze_failed_records", {"run_id": quality_run.run_id, "limit": 5})
        for source, target in (
            ("ods_transactions", "dwd_transactions"),
            ("dws_daily_transaction_summary", "ads_daily_transaction_summary"),
            ("dws_user_transaction_stats", "ads_user_transaction_stats"),
        ):
            self._call_tool(
                toolbox,
                calls,
                "compare_table_counts",
                {"source_table": source, "target_table": target},
            )
        self._call_tool(
            toolbox,
            calls,
            "detect_data_drift",
            {"table": "ods_transactions", "column": "amount", "baseline_days": 7, "current_days": 1},
        )
        self._call_tool(toolbox, calls, "generate_quality_report", {"run_id": quality_run.run_id})

        suggestions = self._suggest_for_failed_rules(toolbox, calls, repository, quality_run)
        consistency = ConsistencyChecker(repository).run(as_of=quality_run.as_of)
        final_answer = self._summary_answer(quality_run, consistency, suggestions, fallback_status)
        citations = self._citations(quality_run, consistency)
        verification = FinancialReportVerifier().verify(
            quality_run=quality_run,
            consistency=consistency,
            suggestions=suggestions,
            final_answer=final_answer,
            citations=citations,
            tool_calls=calls,
        )
        return FinancialAgentReport(
            agent_run_id=f"finagent_{uuid4().hex[:16]}",
            question=question,
            generated_at=datetime.now(timezone.utc),
            status="DEGRADED",
            llm_enabled=False,
            fallback_status=fallback_status,
            model=None,
            final_answer=final_answer,
            tool_calls=calls,
            quality_run=quality_run,
            consistency=consistency,
            suggestions=suggestions,
            citations=citations,
            verification=verification,
            latency_ms=int((time.monotonic() - started) * 1000),
            tokens={},
            error=error,
        )

    # ----- LLM mode --------------------------------------------------------

    def _llm_run(
        self,
        *,
        question: str,
        repository: FinanceRepository,
        tables: list[str] | None,
        run_id: str | None,
        as_of: datetime,
        started: float,
    ) -> FinancialAgentReport:
        toolbox = FinancialToolbox(repository)
        calls: list[AgentToolCall] = []
        quality_run_id = run_id
        if quality_run_id and repository.get_quality_run(quality_run_id) is None:
            raise ValueError(f"Quality run not found: {quality_run_id}")

        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": (
                    "You are a financial data quality agent. Use only tool evidence. "
                    "Never compute counts, amounts, scores, or rates yourself. "
                    "Call run_quality_checks, analyze_failed_records, and generate_quality_report "
                    "before answering. Cite real rule_id and run_id values from tool results. "
                    "Suggestions are read-only; never propose automatic production data writes. "
                    "Final answer must be concise and in the user's language."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Question: {question}\n"
                    f"Finance tables in scope: {', '.join(tables) if tables else 'all'}\n"
                    f"Existing run_id: {run_id or 'none'}\n"
                    f"as_of: {as_of.isoformat()}"
                ),
            },
        ]
        total_tokens = 0
        token_usage: dict[str, Any] = {}
        final_answer = ""
        error: str | None = None

        for _round in range(self.max_rounds):
            response, latency_ms = self.advisor.post_chat_completion(
                {
                    "model": getattr(self.advisor.settings, "model", "unknown"),
                    "temperature": 0.1,
                    "messages": messages,
                    "tools": toolbox.schemas(),
                    "tool_choice": "auto",
                }
            )
            usage = response.get("usage", {}) if isinstance(response, dict) else {}
            if isinstance(usage, dict):
                total_tokens += int(usage.get("total_tokens") or 0)
                token_usage = usage
            message = response["choices"][0]["message"]
            messages.append(message)
            requested_tools = message.get("tool_calls") or []
            if not requested_tools:
                final_answer = message.get("content") or ""
                break
            for call in requested_tools:
                if len(calls) >= self.max_tool_calls:
                    error = "tool-call limit reached"
                    break
                function = call.get("function", {})
                name = function.get("name", "")
                try:
                    arguments = json.loads(function.get("arguments") or "{}")
                except json.JSONDecodeError:
                    arguments = {}
                result = self._call_tool(toolbox, calls, name, arguments)
                if name == "run_quality_checks" and result.get("run_id"):
                    quality_run_id = result["run_id"]
                if name == "generate_quality_report":
                    quality_run_id = (result.get("run") or {}).get("run_id") or quality_run_id
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id", ""),
                        "name": name,
                        "content": json.dumps(result, ensure_ascii=False, default=str),
                    }
                )
            if error:
                break

        if not quality_run_id:
            result = self._call_tool(
                toolbox,
                calls,
                "run_quality_checks",
                {"tables": tables, "as_of": as_of.isoformat()},
            )
            quality_run_id = result.get("run_id")
        quality_run = repository.get_quality_run(quality_run_id) if quality_run_id else None
        if quality_run is None:
            raise RuntimeError("Agent finished without a persisted quality run")

        if not any(call.tool_name == "analyze_failed_records" for call in calls):
            self._call_tool(toolbox, calls, "analyze_failed_records", {"run_id": quality_run.run_id, "limit": 5})
        if not any(call.tool_name == "generate_quality_report" for call in calls):
            self._call_tool(toolbox, calls, "generate_quality_report", {"run_id": quality_run.run_id})

        suggestions = self._suggest_for_failed_rules(toolbox, calls, repository, quality_run)
        consistency = ConsistencyChecker(repository).run(as_of=quality_run.as_of)
        if not final_answer:
            final_answer = self._summary_answer(quality_run, consistency, suggestions, None)
        citations = self._citations(quality_run, consistency)
        verification = FinancialReportVerifier().verify(
            quality_run=quality_run,
            consistency=consistency,
            suggestions=suggestions,
            final_answer=final_answer,
            citations=citations,
            tool_calls=calls,
        )
        status = self._status_from_quality(quality_run)
        return FinancialAgentReport(
            agent_run_id=f"finagent_{uuid4().hex[:16]}",
            question=question,
            generated_at=datetime.now(timezone.utc),
            status=status,
            llm_enabled=True,
            fallback_status=None,
            model=getattr(self.advisor.settings, "model", None),
            final_answer=final_answer,
            tool_calls=calls,
            quality_run=quality_run,
            consistency=consistency,
            suggestions=suggestions,
            citations=citations,
            verification=verification,
            latency_ms=int((time.monotonic() - started) * 1000),
            tokens={
                "total_tokens": total_tokens or None,
                "last_usage": token_usage or {},
                "prompt_version": self.prompt_version,
            },
            error=error,
        )

    # ----- shared helpers --------------------------------------------------

    def _call_tool(
        self,
        toolbox: FinancialToolbox,
        calls: list[AgentToolCall],
        name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        result = toolbox.dispatch(name, arguments)
        calls.append(
            AgentToolCall(
                tool_name=name,
                arguments=arguments,
                result_preview=_preview_tool_result(name, result),
            )
        )
        return result

    def _run_from_tool_result(
        self,
        repository: FinanceRepository,
        result: dict[str, Any],
    ) -> QualityRunResult | None:
        run_id = result.get("run_id")
        if not run_id:
            return None
        return repository.get_quality_run(str(run_id))

    def _suggest_for_failed_rules(
        self,
        toolbox: FinancialToolbox,
        calls: list[AgentToolCall],
        repository: FinanceRepository,
        quality_run: QualityRunResult,
    ) -> list[AgentSuggestion]:
        failed = sorted(
            (result for result in quality_run.results if result.status == "FAIL"),
            key=lambda result: (SEVERITY_WEIGHTS[result.severity], result.failed_count),
            reverse=True,
        )[:3]
        suggestions: list[AgentSuggestion] = []
        for result in failed:
            payload = self._call_tool(
                toolbox,
                calls,
                "suggest_data_fix",
                {"rule_id": result.rule_id, "run_id": quality_run.run_id},
            )
            if "error" in payload:
                continue
            suggestions.append(
                AgentSuggestion(
                    rule_id=payload["rule_id"],
                    title=payload["title"],
                    read_only=True,
                    root_cause_candidates=payload.get("root_cause_candidates", []),
                    suggested_actions=payload.get("suggested_actions", []),
                    verification_steps=payload.get("verification_steps", []),
                    evidence_keys=payload.get("evidence_keys", []),
                )
            )
        return suggestions

    def _summary_answer(
        self,
        quality_run: QualityRunResult,
        consistency: ConsistencyReport,
        suggestions: list[AgentSuggestion],
        fallback_status: str | None,
    ) -> str:
        failed_rules = [
            result.rule_id
            for result in quality_run.results
            if result.status == "FAIL"
        ]
        failed_checks = [check.rule_id for check in consistency.checks if check.status == "FAIL"]
        actions = suggestions[0].suggested_actions[:2] if suggestions else []
        fallback_note = (
            "LLM 分析未启用，以下为确定性检测结果。"
            if fallback_status in {"llm_disabled", "llm_error"}
            else ""
        )
        parts = [
            fallback_note,
            (
                f"运行 {quality_run.run_id}：状态 {quality_run.status}，评分 {quality_run.quality_score}/100，"
                f"{quality_run.failed_rules}/{quality_run.total_rules} 条规则失败，"
                f"异常记录 {quality_run.abnormal_record_count} 条，隔离 {quality_run.quarantine_record_count} 条。"
            ),
            f"主要失败规则：{', '.join(failed_rules[:8]) or '无'}。",
            (
                f"跨层一致性：{consistency.check_count} 项中 {consistency.passed_count} 通过、"
                f"{consistency.failed_count} 失败"
                + (f"（{', '.join(failed_checks[:5])}）。" if failed_checks else "。")
            ),
            (
                f"建议：{'；'.join(actions)}。所有建议均为只读，不会自动修改生产数据。"
                if actions
                else "建议：先复核失败规则与隔离记录，修复后重跑同一 as_of 的检测。"
            ),
        ]
        return " ".join(part for part in parts if part)

    @staticmethod
    def _citations(quality_run: QualityRunResult, consistency: ConsistencyReport) -> list[str]:
        citations = [quality_run.run_id]
        citations.extend(
            result.rule_id for result in quality_run.results if result.status == "FAIL"
        )
        citations.extend(
            check.rule_id for check in consistency.checks if check.status == "FAIL"
        )
        return list(dict.fromkeys(citations))[:30]

    @staticmethod
    def _status_from_quality(quality_run: QualityRunResult) -> str:
        if quality_run.status == "FAIL":
            return "FAIL"
        if quality_run.status == "WARN":
            return "WARN"
        return "PASS"


def _normalize_as_of(as_of: datetime | None) -> datetime:
    value = as_of or FIN_AS_OF
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _preview_tool_result(name: str, result: dict[str, Any]) -> dict[str, Any]:
    if "error" in result:
        return {"error": result["error"]}
    if name == "run_quality_checks":
        return {
            "run_id": result.get("run_id"),
            "status": result.get("status"),
            "quality_score": result.get("quality_score"),
            "failed_rules": result.get("failed_rules"),
            "quarantine_record_count": result.get("quarantine_record_count"),
        }
    if name == "analyze_failed_records":
        return {
            "run_id": result.get("run_id"),
            "total_quarantine_records": result.get("total_quarantine_records"),
            "group_count": result.get("group_count"),
        }
    if name == "compare_table_counts":
        return {
            "source_table": result.get("source_table"),
            "target_table": result.get("target_table"),
            "source_count": result.get("source_count"),
            "target_count": result.get("target_count"),
            "difference": result.get("difference"),
            "status": result.get("status"),
        }
    if name == "detect_data_drift":
        return {
            "table": result.get("table"),
            "column": result.get("column"),
            "drift_score": result.get("drift_score"),
            "status": result.get("status"),
        }
    if name == "generate_quality_report":
        return {
            "run_id": (result.get("run") or {}).get("run_id"),
            "failed_rule_count": len(result.get("failed_rules", [])),
            "consistency_status": (result.get("consistency_summary") or {}).get("status"),
        }
    if name == "suggest_data_fix":
        return {
            "rule_id": result.get("rule_id"),
            "read_only": result.get("read_only"),
            "action_count": len(result.get("suggested_actions", [])),
        }
    if name == "profile_dataset":
        return {"table_name": result.get("table_name"), "row_count": result.get("row_count")}
    if name == "get_table_schema":
        return {
            "table_name": result.get("table_name"),
            "layer": result.get("layer"),
            "row_count": result.get("row_count"),
        }
    return {"keys": list(result.keys())[:8]}
