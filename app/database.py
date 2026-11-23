"""SQLite plumbing for the financial data-quality warehouse."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "data" / "finance" / "sql" / "001_schema.sql"
DWD_SQL_PATH = ROOT / "data" / "finance" / "sql" / "002_dwd.sql"
DWS_SQL_PATH = ROOT / "data" / "finance" / "sql" / "003_dws.sql"
ADS_SQL_PATH = ROOT / "data" / "finance" / "sql" / "004_ads.sql"
QUALITY_SCHEMA_PATH = ROOT / "data" / "finance" / "sql" / "005_quality_metadata.sql"
AGENT_SCHEMA_PATH = ROOT / "data" / "finance" / "sql" / "006_agent_logs.sql"
DEFAULT_DB_PATH = ROOT / ".data" / "financial_quality.sqlite"


def resolve_db_path(path: str | Path | None = None) -> Path:
    value = path or os.getenv("FINANCE_DB_PATH") or DEFAULT_DB_PATH
    return Path(value).expanduser().resolve()


class Database:
    """Small SQLite helper with explicit read-only connections."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = resolve_db_path(path)

    @contextmanager
    def connection(self, read_only: bool = False) -> Iterator[sqlite3.Connection]:
        if read_only:
            uri = f"{self.path.as_uri()}?mode=ro"
            connection = sqlite3.connect(uri, uri=True)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self.path)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            if not read_only:
                connection.commit()
        except Exception:
            if not read_only:
                connection.rollback()
            raise
        finally:
            connection.close()

    def initialize_schema(self) -> None:
        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        quality_schema = QUALITY_SCHEMA_PATH.read_text(encoding="utf-8")
        agent_schema = AGENT_SCHEMA_PATH.read_text(encoding="utf-8")
        with self.connection() as connection:
            connection.executescript(schema)
            connection.executescript(quality_schema)
            connection.executescript(agent_schema)

    def execute_script(self, sql_path: str | Path) -> None:
        script = Path(sql_path).read_text(encoding="utf-8")
        with self.connection() as connection:
            connection.executescript(script)

    def fetch_all(self, sql: str, params: dict[str, Any] | Sequence[Any] | None = None) -> list[dict[str, Any]]:
        with self.connection(read_only=True) as connection:
            cursor = connection.execute(sql, params or {})
            return [dict(row) for row in cursor.fetchall()]

    def fetch_one(self, sql: str, params: dict[str, Any] | Sequence[Any] | None = None) -> dict[str, Any] | None:
        rows = self.fetch_all(sql, params)
        return rows[0] if rows else None

    def scalar(self, sql: str, params: dict[str, Any] | Sequence[Any] | None = None) -> Any:
        rows = self.fetch_all(sql, params)
        if not rows:
            return None
        return next(iter(rows[0].values()))

    def table_count(self, table: str) -> int:
        return int(self.scalar(f'SELECT COUNT(*) FROM "{table}"') or 0)

    def table_columns(self, table: str) -> list[dict[str, Any]]:
        with self.connection(read_only=True) as connection:
            cursor = connection.execute(f'PRAGMA table_info("{table}")')
            return [
                {
                    "name": row["name"],
                    "type": row["type"] or "TEXT",
                    "notnull": bool(row["notnull"]),
                    "primary_key": bool(row["pk"]),
                }
                for row in cursor.fetchall()
            ]

    def table_exists(self, table: str) -> bool:
        value = self.scalar(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = :name",
            {"name": table},
        )
        return value is not None
