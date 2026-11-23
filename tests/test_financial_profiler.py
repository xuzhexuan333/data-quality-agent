from __future__ import annotations

import pytest

from app.financial_profiler import FinancialProfiler


def test_profile_ods_transactions(seeded_repo):
    profile = FinancialProfiler(seeded_repo).profile("ods_transactions")
    columns = {column.column: column for column in profile.columns}

    assert profile.table_name == "ods_transactions"
    assert profile.layer == "ods"
    assert profile.row_count == 299
    assert profile.column_count == 11
    assert columns["user_id"].missing_count == 1
    assert columns["amount"].numeric_invalid_count == 1
    assert columns["amount"].max_value == 8_000_000.0
    assert columns["status"].top_values
    assert columns["transaction_id"].unique_count == 298


def test_profile_empty_dwd_table(empty_repo):
    profile = FinancialProfiler(empty_repo).profile("dwd_users")

    assert profile.row_count == 0
    assert profile.column_count == 10
    assert all(column.missing_rate == 0 for column in profile.columns)


def test_profile_unknown_table(seeded_repo):
    with pytest.raises(KeyError, match="Unknown finance table"):
        FinancialProfiler(seeded_repo).profile("ads_missing")
