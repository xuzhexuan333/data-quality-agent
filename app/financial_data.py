"""Finance warehouse catalog, SQLite bootstrap, and read-only data access."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from app.agent_store import AgentStore
from app.database import ADS_SQL_PATH, DWD_SQL_PATH, DWS_SQL_PATH, ROOT, Database
from app.models import (
    AgentRunSummary,
    FinancialAgentReport,
    QualityRule,
    QualityRunResult,
    QualityRunSummary,
    TableColumn,
    TableSchema,
)
from app.quality_store import QualityStore

FIN_AS_OF = datetime(2026, 8, 8, 12, 0, tzinfo=timezone.utc)
FINANCE_DATA_DIR = ROOT / "data" / "finance"
ODS_DIR = FINANCE_DATA_DIR / "ods"
DWD_DIR = FINANCE_DATA_DIR / "dwd"


@dataclass(frozen=True)
class TableMeta:
    name: str
    layer: str
    description: str
    primary_key: str
    expected_columns: tuple[str, ...]
    numeric_columns: tuple[str, ...] = ()
    boolean_columns: tuple[str, ...] = ()

    @property
    def columns(self) -> tuple[str, ...]:
        return self.expected_columns


TABLES: dict[str, TableMeta] = {
    "ods_users": TableMeta(
        name="ods_users",
        layer="ods",
        description="Raw user snapshot landed from the upstream user service.",
        primary_key="user_id",
        expected_columns=(
            "user_id",
            "user_name",
            "city",
            "user_level",
            "status",
            "created_at",
            "updated_at",
        ),
    ),
    "ods_accounts": TableMeta(
        name="ods_accounts",
        layer="ods",
        description="Raw bank account snapshot landed from the account service.",
        primary_key="account_id",
        expected_columns=(
            "account_id",
            "user_id",
            "account_type",
            "currency",
            "balance",
            "status",
            "opened_at",
            "updated_at",
        ),
        numeric_columns=("balance",),
    ),
    "ods_transactions": TableMeta(
        name="ods_transactions",
        layer="ods",
        description="Raw financial transaction events landed from the payment gateway.",
        primary_key="transaction_id",
        expected_columns=(
            "transaction_id",
            "user_id",
            "account_id",
            "amount",
            "currency",
            "transaction_type",
            "status",
            "channel",
            "transaction_time",
            "updated_at",
        ),
        numeric_columns=("amount",),
    ),
    "dwd_users": TableMeta(
        name="dwd_users",
        layer="dwd",
        description="User dimension with SCD Type 2 history versions.",
        primary_key="user_id",
        expected_columns=(
            "user_id",
            "user_name",
            "city",
            "user_level",
            "status",
            "valid_from",
            "valid_to",
            "is_current",
            "version",
            "updated_at",
        ),
        numeric_columns=("version",),
        boolean_columns=("is_current",),
    ),
    "dwd_accounts": TableMeta(
        name="dwd_accounts",
        layer="dwd",
        description="Cleaned account detail derived from ODS accounts.",
        primary_key="account_id",
        expected_columns=(
            "account_id",
            "user_id",
            "account_type",
            "currency",
            "balance",
            "status",
            "opened_at",
            "updated_at",
            "load_date",
        ),
        numeric_columns=("balance",),
    ),
    "dwd_transactions": TableMeta(
        name="dwd_transactions",
        layer="dwd",
        description="De-duplicated transaction detail derived from ODS transactions.",
        primary_key="transaction_id",
        expected_columns=(
            "transaction_id",
            "user_id",
            "account_id",
            "amount",
            "currency",
            "transaction_type",
            "status",
            "channel",
            "transaction_time",
            "updated_at",
            "load_date",
        ),
        numeric_columns=("amount",),
    ),
    "dws_daily_transaction_summary": TableMeta(
        name="dws_daily_transaction_summary",
        layer="dws",
        description="Daily transaction count and amount summary derived from DWD transactions.",
        primary_key="summary_date",
        expected_columns=(
            "summary_date",
            "currency",
            "transaction_count",
            "success_count",
            "failed_count",
            "refund_count",
            "pending_count",
            "total_amount",
            "success_amount",
            "updated_at",
        ),
        numeric_columns=("transaction_count", "success_count", "failed_count", "refund_count", "pending_count", "total_amount", "success_amount"),
    ),
    "dws_user_transaction_stats": TableMeta(
        name="dws_user_transaction_stats",
        layer="dws",
        description="User-level transaction aggregates derived from DWD transactions.",
        primary_key="user_id",
        expected_columns=(
            "user_id",
            "transaction_count",
            "success_count",
            "total_amount",
            "success_amount",
            "last_transaction_at",
            "updated_at",
        ),
        numeric_columns=("transaction_count", "success_count", "total_amount", "success_amount"),
    ),
    "ads_daily_transaction_summary": TableMeta(
        name="ads_daily_transaction_summary",
        layer="ads",
        description="Application-facing daily transaction metrics derived from DWS.",
        primary_key="report_date",
        expected_columns=(
            "report_date",
            "currency",
            "transaction_count",
            "total_amount",
            "avg_amount",
            "success_rate",
            "updated_at",
        ),
        numeric_columns=("transaction_count", "total_amount", "avg_amount", "success_rate"),
    ),
    "ads_user_transaction_stats": TableMeta(
        name="ads_user_transaction_stats",
        layer="ads",
        description="Application-facing user transaction metrics derived from DWS.",
        primary_key="user_id",
        expected_columns=(
            "user_id",
            "transaction_count",
            "total_amount",
            "user_rank",
            "updated_at",
        ),
        numeric_columns=("transaction_count", "total_amount", "user_rank"),
    ),
}

LAYERS: tuple[str, ...] = ("ods", "dwd", "dws", "ads")


def list_layers() -> list[str]:
    return list(LAYERS)


def _readonly_sql(sql: str) -> str:
    head = sql.lstrip().lower()
    if not head.startswith(("select", "with", "pragma")):
        raise ValueError("Only read-only SELECT/WITH/PRAGMA statements are allowed")
    return sql


class FinanceRepository:
    """Owns the SQLite warehouse, seed bootstrap, and query surface."""

    def __init__(
        self,
        db_path: str | Path | None = None,
        auto_seed: bool | None = None,
    ) -> None:
        self.db = Database(db_path)
        self.db.initialize_schema()
        self.quality_store = QualityStore(self.db)
        self.quality_store.sync_rules()
        self.agent_store = AgentStore(self.db)
        if auto_seed is None:
            auto_seed = os.getenv("FINANCE_AUTO_SEED", "1").lower() not in {"0", "false", "no"}
        if auto_seed:
            self.ensure_seeded()

    # ----- quality metadata ------------------------------------------------

    def persist_quality_run(self, run: QualityRunResult) -> QualityRunResult:
        from app.quarantine import build_quarantine_records

        records = build_quarantine_records(self, run)
        return self.quality_store.save_run(run, records)

    def get_quality_run(self, run_id: str) -> QualityRunResult | None:
        return self.quality_store.get_run(run_id)

    def list_quality_runs(
        self,
        *,
        limit: int = 20,
        table_name: str | None = None,
        status: str | None = None,
    ) -> list[QualityRunSummary]:
        return self.quality_store.list_runs(limit=limit, table_name=table_name, status=status)

    def set_rule_enabled(self, rule_id: str, enabled: bool) -> QualityRule:
        return self.quality_store.set_rule_enabled(rule_id, enabled)

    def save_agent_report(self, report: FinancialAgentReport) -> FinancialAgentReport:
        return self.agent_store.save(report)

    def get_agent_report(self, agent_run_id: str) -> FinancialAgentReport | None:
        return self.agent_store.get(agent_run_id)

    def list_agent_runs(self, *, limit: int = 20, status: str | None = None) -> list[AgentRunSummary]:
        return self.agent_store.list(limit=limit, status=status)

    # ----- catalog ---------------------------------------------------------

    def table_meta(self, table_name: str) -> TableMeta:
        try:
            return TABLES[table_name]
        except KeyError as exc:
            raise KeyError(f"Unknown finance table: {table_name}") from exc

    def table_names(self, layer: str | None = None) -> list[str]:
        names = [name for name, meta in TABLES.items() if layer is None or meta.layer == layer]
        return names

    def list_table_schemas(self, layer: str | None = None) -> list[TableSchema]:
        return [self.get_table_schema(name) for name in self.table_names(layer)]

    def get_table_schema(self, table_name: str) -> TableSchema:
        meta = self.table_meta(table_name)
        columns = self.db.table_columns(table_name)
        return TableSchema(
            table_name=table_name,
            layer=meta.layer,
            description=meta.description,
            primary_key=meta.primary_key,
            row_count=self.db.table_count(table_name),
            columns=[
                TableColumn(
                    name=column["name"],
                    data_type=column["type"],
                    nullable=not column["notnull"],
                    primary_key=column["primary_key"],
                )
                for column in columns
            ],
        )

    def actual_columns(self, table_name: str) -> list[str]:
        return [column["name"] for column in self.db.table_columns(table_name)]

    # ----- seed / writes ---------------------------------------------------

    def ensure_seeded(self) -> bool:
        if self.db.table_count("ods_transactions") == 0:
            self.bootstrap()
            return True
        if not self._derived_layers_ready():
            self._build_derived_layers()
        return False

    def bootstrap(self, reset: bool = False) -> None:
        if reset:
            self._clear_warehouse()
        with self.db.connection() as connection:
            self._load_csv(connection, "ods_users", ODS_DIR / "users.csv")
            self._load_csv(connection, "ods_accounts", ODS_DIR / "accounts.csv")
            self._load_csv(connection, "ods_transactions", ODS_DIR / "transactions.csv")
            self._load_csv(connection, "dwd_users", DWD_DIR / "users.csv")
            connection.executescript(DWD_SQL_PATH.read_text(encoding="utf-8"))
            connection.executescript(DWS_SQL_PATH.read_text(encoding="utf-8"))
            connection.executescript(ADS_SQL_PATH.read_text(encoding="utf-8"))

    def _derived_layers_ready(self) -> bool:
        return all(
            self.db.table_exists(table_name) and self.db.table_count(table_name) > 0
            for table_name in ("dws_daily_transaction_summary", "ads_daily_transaction_summary")
        )

    def _build_derived_layers(self) -> None:
        with self.db.connection() as connection:
            connection.executescript(DWS_SQL_PATH.read_text(encoding="utf-8"))
            connection.executescript(ADS_SQL_PATH.read_text(encoding="utf-8"))

    def _clear_warehouse(self) -> None:
        with self.db.connection() as connection:
            existing = {
                row["name"]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            for table_name in TABLES:
                if table_name in existing:
                    connection.execute(f'DELETE FROM "{table_name}"')

    def _load_csv(self, connection: Any, table_name: str, path: Path) -> int:
        meta = self.table_meta(table_name)
        if not path.exists():
            raise FileNotFoundError(f"Missing finance seed file: {path}")
        frame = pd.read_csv(path, dtype=str, keep_default_na=True)
        missing = [column for column in meta.expected_columns if column not in frame.columns]
        if missing:
            raise ValueError(f"{path.name} is missing columns: {missing}")

        placeholders = ", ".join("?" for _ in meta.expected_columns)
        columns_sql = ", ".join(f'"{column}"' for column in meta.expected_columns)
        values: list[tuple[Any, ...]] = []
        for record in frame.to_dict("records"):
            row: list[Any] = []
            for column in meta.expected_columns:
                row.append(self._coerce_seed_value(record.get(column), column, meta))
            values.append(tuple(row))
        connection.executemany(
            f'INSERT INTO "{table_name}" ({columns_sql}) VALUES ({placeholders})',
            values,
        )
        return len(values)

    @staticmethod
    def _coerce_seed_value(value: Any, column: str, meta: TableMeta) -> Any:
        if value is None or (isinstance(value, float) and pd.isna(value)) or pd.isna(value):
            return None
        text = str(value).strip()
        if text == "":
            return None
        if column in meta.boolean_columns:
            return 1 if text.lower() in {"1", "true", "yes"} else 0
        if column in meta.numeric_columns:
            try:
                return float(text)
            except ValueError:
                # Preserve raw invalid values so FIN-TYP-002 can locate them.
                return text
        return text

    def insert_rows(self, table_name: str, rows: list[dict[str, Any]], replace: bool = False) -> int:
        """Insert test or scenario rows using the same table whitelist."""
        self.table_meta(table_name)
        if not rows:
            return 0
        columns = list(rows[0].keys())
        allowed = set(self.actual_columns(table_name))
        unknown = [column for column in columns if column not in allowed]
        if unknown:
            raise ValueError(f"Unknown columns for {table_name}: {unknown}")
        columns_sql = ", ".join(f'"{column}"' for column in columns)
        placeholders = ", ".join("?" for _ in columns)
        values = [tuple(row.get(column) for column in columns) for row in rows]
        with self.db.connection() as connection:
            if replace:
                connection.execute(f'DELETE FROM "{table_name}"')
            connection.executemany(
                f'INSERT INTO "{table_name}" ({columns_sql}) VALUES ({placeholders})',
                values,
            )
        return len(values)

    def clear_table(self, table_name: str) -> None:
        self.table_meta(table_name)
        with self.db.connection() as connection:
            connection.execute(f'DELETE FROM "{table_name}"')

    # ----- reads -----------------------------------------------------------

    def query(self, sql: str, params: dict[str, Any] | tuple[Any, ...] | None = None) -> list[dict[str, Any]]:
        return self.db.fetch_all(_readonly_sql(sql), params)

    def query_df(self, sql: str, params: dict[str, Any] | tuple[Any, ...] | None = None) -> pd.DataFrame:
        _readonly_sql(sql)
        with self.db.connection(read_only=True) as connection:
            return pd.read_sql_query(sql, connection, params=params)

    def load_table(self, table_name: str) -> pd.DataFrame:
        self.table_meta(table_name)
        return self.query_df(f'SELECT * FROM "{table_name}"')

    def table_count(self, table_name: str) -> int:
        self.table_meta(table_name)
        return self.db.table_count(table_name)
