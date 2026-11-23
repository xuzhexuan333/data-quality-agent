"""Persistence for financial agent execution logs."""

from __future__ import annotations

from typing import Any

from app.database import Database
from app.models import AgentRunSummary, FinancialAgentReport


class AgentStore:
    def __init__(self, database: Database) -> None:
        self.db = database

    def save(self, report: FinancialAgentReport) -> FinancialAgentReport:
        quality_run_id = report.quality_run.run_id if report.quality_run else None
        with self.db.connection() as connection:
            connection.execute(
                """
                INSERT INTO agent_execution_logs (
                    agent_run_id, question, status, llm_enabled, fallback_status,
                    model, quality_run_id, report_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(agent_run_id) DO UPDATE SET
                    question = excluded.question,
                    status = excluded.status,
                    llm_enabled = excluded.llm_enabled,
                    fallback_status = excluded.fallback_status,
                    model = excluded.model,
                    quality_run_id = excluded.quality_run_id,
                    report_json = excluded.report_json,
                    created_at = excluded.created_at
                """,
                (
                    report.agent_run_id,
                    report.question,
                    report.status,
                    1 if report.llm_enabled else 0,
                    report.fallback_status,
                    report.model,
                    quality_run_id,
                    report.model_dump_json(),
                    report.generated_at.isoformat(),
                ),
            )
        return report

    def get(self, agent_run_id: str) -> FinancialAgentReport | None:
        with self.db.connection(read_only=True) as connection:
            row = connection.execute(
                "SELECT report_json FROM agent_execution_logs WHERE agent_run_id = ?",
                (agent_run_id,),
            ).fetchone()
        if row is None:
            return None
        return FinancialAgentReport.model_validate_json(row["report_json"])

    def list(self, *, limit: int = 20, status: str | None = None) -> list[AgentRunSummary]:
        bounded_limit = max(1, min(limit, 100))
        params: list[Any] = []
        where = ""
        if status:
            where = "WHERE status = ?"
            params.append(status)
        params.append(bounded_limit)
        with self.db.connection(read_only=True) as connection:
            rows = connection.execute(
                f"""
                SELECT agent_run_id, question, status, llm_enabled, fallback_status,
                       model, quality_run_id, report_json, created_at
                FROM agent_execution_logs
                {where}
                ORDER BY created_at DESC, rowid DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        summaries = []
        for row in rows:
            latency_ms = 0
            try:
                report = FinancialAgentReport.model_validate_json(row["report_json"])
                latency_ms = report.latency_ms
            except Exception:  # noqa: BLE001 - old/broken rows should not break listing
                latency_ms = 0
            summaries.append(
                AgentRunSummary(
                    agent_run_id=row["agent_run_id"],
                    question=row["question"],
                    status=row["status"],
                    llm_enabled=bool(row["llm_enabled"]),
                    fallback_status=row["fallback_status"],
                    model=row["model"],
                    quality_run_id=row["quality_run_id"],
                    latency_ms=latency_ms,
                    created_at=row["created_at"],
                )
            )
        return summaries
