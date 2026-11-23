"""Quarantine record construction, query, status updates, and CSV export."""

from __future__ import annotations

import csv
import io
import json
from datetime import date
from typing import Any

from app.financial_data import TABLES, FinanceRepository
from app.models import QualityRunResult, QuarantineRecord, RuleResult, RuleType, Severity
from app.quality_rules import all_rules

QUARANTINE_STATUSES = {"OPEN", "ACKNOWLEDGED", "IGNORED"}


def build_quarantine_records(
    repository: FinanceRepository,
    run: QualityRunResult,
) -> list[QuarantineRecord]:
    """Materialize failed rule keys into quarantine records with source payloads."""
    rule_map = {rule.rule_id: rule for rule in all_rules()}
    records: list[QuarantineRecord] = []
    seen: set[tuple[str, str]] = set()
    for result in run.results:
        if result.status != "FAIL" or not result.failed_record_keys:
            continue
        rule = rule_map.get(result.rule_id)
        if rule is None:
            continue
        for key in result.failed_record_keys:
            dedupe_key = (result.rule_id, key)
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            records.append(
                QuarantineRecord(
                    run_id=run.run_id,
                    rule_id=result.rule_id,
                    rule_name=result.rule_name,
                    table_name=result.table_name,
                    layer=TABLES[result.table_name].layer,
                    record_key=key,
                    record=_load_record(repository, result, rule.rule_type, key),
                    reason=_build_reason(result, key),
                    severity=result.severity,
                    discovered_at=run.finished_at,
                    status="OPEN",
                )
            )
    return records


def _load_record(
    repository: FinanceRepository,
    result: RuleResult,
    rule_type: RuleType,
    key: str,
) -> dict[str, Any]:
    if rule_type == RuleType.cross_table:
        return {
            "kind": "cross_layer_difference",
            "record_key": key,
            "source_table": result.evidence.get("source_table"),
            "target_table": result.evidence.get("target_table"),
            "date_from": result.evidence.get("date_from"),
            "date_to": result.evidence.get("date_to"),
            "metrics": result.evidence.get("metrics", []),
            "sample_differences": result.evidence.get("sample_differences", []),
        }

    table = result.table_name
    primary_key = TABLES[table].primary_key
    rows: list[dict[str, Any]]
    if key.startswith("row:"):
        try:
            row_id = int(key.split(":", 1)[1])
        except (TypeError, ValueError):
            row_id = -1
        rows = repository.query(f'SELECT * FROM "{table}" WHERE row_id = :row_id', {"row_id": row_id})
    elif table == "dwd_users" and ":" in key:
        user_id, version_text = key.split(":", 1)
        try:
            version = int(version_text)
        except ValueError:
            version = -1
        rows = repository.query(
            f'SELECT * FROM "{table}" WHERE user_id = :user_id AND version = :version',
            {"user_id": user_id, "version": version},
        )
    else:
        rows = repository.query(
            f'SELECT * FROM "{table}" WHERE "{primary_key}" = :record_key',
            {"record_key": key},
        )

    if len(rows) == 1:
        return rows[0]
    if len(rows) > 1:
        return {"records": rows, "record_count": len(rows)}
    return {"record_key": key, "note": "source record not found"}


def _build_reason(result: RuleResult, key: str) -> str:
    sample_failures = result.evidence.get("sample_failures") or []
    sample_differences = result.evidence.get("sample_differences") or []
    missing_columns = result.evidence.get("missing_columns")
    if missing_columns:
        return f"{result.rule_name}: missing columns {missing_columns}"[:500]
    if sample_failures:
        detail = json.dumps(sample_failures[0], ensure_ascii=False, default=str)
        return f"{result.rule_name}: {detail}"[:500]
    if sample_differences:
        matching = [difference for difference in sample_differences if str(difference.get("key")) == key]
        if matching:
            detail = json.dumps(matching[0], ensure_ascii=False, default=str)
        else:
            detail = json.dumps(
                {
                    "key": key,
                    "source_table": result.evidence.get("source_table"),
                    "target_table": result.evidence.get("target_table"),
                },
                ensure_ascii=False,
            )
        return f"{result.rule_name}: {detail}"[:500]
    return f"{result.rule_name}: failed record {key}"[:500]


class QuarantineService:
    def __init__(self, repository: FinanceRepository) -> None:
        self.repository = repository

    def list_records(
        self,
        *,
        table_name: str | None = None,
        rule_id: str | None = None,
        severity: str | None = None,
        status: str | None = None,
        run_id: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[int, list[QuarantineRecord]]:
        where, params = self._where(
            table_name=table_name,
            rule_id=rule_id,
            severity=severity,
            status=status,
            run_id=run_id,
            date_from=date_from,
            date_to=date_to,
        )
        bounded_limit = max(1, min(limit, 500))
        bounded_offset = max(0, offset)
        with self.repository.db.connection(read_only=True) as connection:
            total = connection.execute(
                f"SELECT COUNT(*) AS total FROM quarantine_records {where}",
                params,
            ).fetchone()["total"]
            rows = connection.execute(
                f"""
                SELECT *
                FROM quarantine_records
                {where}
                ORDER BY discovered_at DESC, id DESC
                LIMIT ? OFFSET ?
                """,
                [*params, bounded_limit, bounded_offset],
            ).fetchall()
        return int(total), [self._to_model(row) for row in rows]

    def get_record(self, record_id: int) -> QuarantineRecord | None:
        with self.repository.db.connection(read_only=True) as connection:
            row = connection.execute(
                "SELECT * FROM quarantine_records WHERE id = ?",
                (record_id,),
            ).fetchone()
        return self._to_model(row) if row else None

    def update_status(self, record_id: int, status: str) -> QuarantineRecord | None:
        normalized = status.upper()
        if normalized not in QUARANTINE_STATUSES:
            raise ValueError(f"Unknown quarantine status: {status}")
        with self.repository.db.connection() as connection:
            cursor = connection.execute(
                "UPDATE quarantine_records SET status = ? WHERE id = ?",
                (normalized, record_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get_record(record_id)

    def export_csv(
        self,
        *,
        table_name: str | None = None,
        rule_id: str | None = None,
        severity: str | None = None,
        status: str | None = None,
        run_id: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> str:
        where, params = self._where(
            table_name=table_name,
            rule_id=rule_id,
            severity=severity,
            status=status,
            run_id=run_id,
            date_from=date_from,
            date_to=date_to,
        )
        with self.repository.db.connection(read_only=True) as connection:
            rows = connection.execute(
                f"""
                SELECT *
                FROM quarantine_records
                {where}
                ORDER BY discovered_at DESC, id DESC
                """,
                params,
            ).fetchall()

        buffer = io.StringIO()
        fieldnames = [
            "id",
            "run_id",
            "rule_id",
            "rule_name",
            "table_name",
            "layer",
            "record_key",
            "severity",
            "status",
            "reason",
            "discovered_at",
            "record_json",
        ]
        writer = csv.DictWriter(buffer, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    field: _csv_safe(row[field])
                    for field in fieldnames
                    if field != "record_json"
                }
                | {"record_json": _csv_safe(row["record_json"])}
            )
        return buffer.getvalue()

    # ----- helpers ---------------------------------------------------------

    def _where(
        self,
        *,
        table_name: str | None,
        rule_id: str | None,
        severity: str | None,
        status: str | None,
        run_id: str | None,
        date_from: date | None,
        date_to: date | None,
    ) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if table_name:
            clauses.append("table_name = ?")
            params.append(table_name)
        if rule_id:
            clauses.append("rule_id = ?")
            params.append(rule_id)
        if severity:
            clauses.append("severity = ?")
            params.append(severity.upper())
        if status:
            clauses.append("status = ?")
            params.append(status.upper())
        if run_id:
            clauses.append("run_id = ?")
            params.append(run_id)
        if date_from:
            clauses.append("date(discovered_at) >= ?")
            params.append(date_from.isoformat())
        if date_to:
            clauses.append("date(discovered_at) <= ?")
            params.append(date_to.isoformat())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return where, params

    @staticmethod
    def _to_model(row: Any) -> QuarantineRecord:
        return QuarantineRecord(
            id=row["id"],
            run_id=row["run_id"],
            rule_id=row["rule_id"],
            rule_name=row["rule_name"],
            table_name=row["table_name"],
            layer=row["layer"],
            record_key=row["record_key"],
            record=json.loads(row["record_json"]),
            reason=row["reason"],
            severity=Severity(row["severity"]),
            discovered_at=row["discovered_at"],
            status=row["status"],
        )


def _csv_safe(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    if value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value
