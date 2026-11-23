"""Build the Phase 1 finance warehouse in SQLite from committed seed CSVs."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.financial_data import TABLES, FinanceRepository  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the finance warehouse SQLite database.")
    parser.add_argument("--db", default=None, help="SQLite path (default: FINANCE_DB_PATH or .data/financial_quality.sqlite)")
    parser.add_argument("--keep", action="store_true", help="Do not clear existing warehouse rows before loading")
    args = parser.parse_args()

    repository = FinanceRepository(db_path=args.db, auto_seed=False)
    repository.bootstrap(reset=not args.keep)
    print(f"database: {repository.db.path}")
    for table_name in TABLES:
        print(f"{table_name}: {repository.table_count(table_name)} rows")


if __name__ == "__main__":
    main()
