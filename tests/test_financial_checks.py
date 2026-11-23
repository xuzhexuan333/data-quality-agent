from __future__ import annotations

import sqlite3
from collections import defaultdict

import pytest

from app.financial_checks import FinancialQualityEngine
from app.quality_rules import reset_rule_overrides, set_rule_enabled
from app.sql_checks import SQL_CHECKS


def transaction(index: int = 1, **overrides):
    row = {
        "transaction_id": f"T{index:06d}",
        "user_id": "U1",
        "account_id": "A1",
        "amount": 100.0 + index,
        "currency": "CNY",
        "transaction_type": "PAYMENT",
        "status": "SUCCESS",
        "channel": "APP",
        "transaction_time": "2026-08-08T10:00:00",
        "updated_at": "2026-08-08T10:00:00",
    }
    row.update(overrides)
    return row


def clean_fixture(repo) -> None:
    repo._build_derived_layers()
    repo.insert_rows(
        "ods_users",
        [
            {"user_id": "U1", "user_name": "User 1", "city": "Shanghai", "user_level": "GOLD", "status": "ACTIVE", "created_at": "2025-01-01T00:00:00", "updated_at": "2026-08-01T00:00:00"},
            {"user_id": "U2", "user_name": "User 2", "city": "Beijing", "user_level": "SILVER", "status": "ACTIVE", "created_at": "2025-01-01T00:00:00", "updated_at": "2026-08-01T00:00:00"},
        ],
    )
    repo.insert_rows(
        "ods_accounts",
        [
            {"account_id": "A1", "user_id": "U1", "account_type": "SAVINGS", "currency": "CNY", "balance": 1000.0, "status": "ACTIVE", "opened_at": "2025-01-01T00:00:00", "updated_at": "2026-08-01T00:00:00"},
            {"account_id": "A2", "user_id": "U2", "account_type": "CHECKING", "currency": "CNY", "balance": 2000.0, "status": "ACTIVE", "opened_at": "2025-01-01T00:00:00", "updated_at": "2026-08-01T00:00:00"},
        ],
    )
    rows = []
    index = 0
    for day in range(1, 9):
        for minute in range(10):
            index += 1
            owner = "U1" if index % 2 else "U2"
            account = "A1" if owner == "U1" else "A2"
            rows.append(
                transaction(
                    index,
                    user_id=owner,
                    account_id=account,
                    transaction_time=f"2026-08-{day:02d}T10:{minute:02d}:00",
                    updated_at=f"2026-08-{day:02d}T10:{minute:02d}:00",
                )
            )
    repo.insert_rows("ods_transactions", rows)
    repo.insert_rows("dwd_transactions", [{**row, "load_date": "2026-08-08"} for row in rows])
    repo.insert_rows(
        "dwd_users",
        [
            {"user_id": "U1", "user_name": "User 1", "status": "ACTIVE", "valid_from": "2025-01-01T00:00:00", "valid_to": None, "is_current": 1, "version": 1, "updated_at": "2026-08-01T00:00:00"},
            {"user_id": "U2", "user_name": "User 2", "status": "ACTIVE", "valid_from": "2025-01-01T00:00:00", "valid_to": None, "is_current": 1, "version": 1, "updated_at": "2026-08-01T00:00:00"},
        ],
    )

    daily: dict[str, dict[str, float]] = defaultdict(lambda: {"count": 0, "amount": 0.0})
    users: dict[str, dict[str, object]] = defaultdict(lambda: {"count": 0, "amount": 0.0, "last": ""})
    for row in rows:
        day = str(row["transaction_time"])[:10]
        daily[day]["count"] += 1
        daily[day]["amount"] += float(row["amount"])
        user = users[str(row["user_id"])]
        user["count"] = int(user["count"]) + 1
        user["amount"] = float(user["amount"]) + float(row["amount"])
        user["last"] = max(str(user["last"]), str(row["transaction_time"]))

    repo.insert_rows(
        "dws_daily_transaction_summary",
        [
            {
                "summary_date": day,
                "currency": "CNY",
                "transaction_count": int(values["count"]),
                "success_count": int(values["count"]),
                "failed_count": 0,
                "refund_count": 0,
                "pending_count": 0,
                "total_amount": round(float(values["amount"]), 2),
                "success_amount": round(float(values["amount"]), 2),
                "updated_at": "2026-08-08T12:00:00Z",
            }
            for day, values in sorted(daily.items())
        ],
    )
    repo.insert_rows(
        "dws_user_transaction_stats",
        [
            {
                "user_id": user_id,
                "transaction_count": int(values["count"]),
                "success_count": int(values["count"]),
                "total_amount": round(float(values["amount"]), 2),
                "success_amount": round(float(values["amount"]), 2),
                "last_transaction_at": values["last"],
                "updated_at": "2026-08-08T12:00:00Z",
            }
            for user_id, values in sorted(users.items())
        ],
    )
    repo.insert_rows(
        "ads_daily_transaction_summary",
        [
            {
                "report_date": day,
                "currency": "CNY",
                "transaction_count": int(values["count"]),
                "total_amount": round(float(values["amount"]), 2),
                "avg_amount": round(float(values["amount"]) / int(values["count"]), 2),
                "success_rate": 1.0,
                "updated_at": "2026-08-08T12:00:00Z",
            }
            for day, values in sorted(daily.items())
        ],
    )
    repo.insert_rows(
        "ads_user_transaction_stats",
        [
            {
                "user_id": user_id,
                "transaction_count": int(values["count"]),
                "total_amount": round(float(values["amount"]), 2),
                "user_rank": rank,
                "updated_at": "2026-08-08T12:00:00Z",
            }
            for rank, (user_id, values) in enumerate(
                sorted(users.items(), key=lambda item: float(item[1]["amount"]), reverse=True),
                start=1,
            )
        ],
    )


def test_seeded_catalog_counts(seeded_repo):
    assert seeded_repo.table_count("ods_users") == 40
    assert seeded_repo.table_count("ods_accounts") == 61
    assert seeded_repo.table_count("ods_transactions") == 299
    assert seeded_repo.table_count("dwd_users") == 45
    assert seeded_repo.table_count("dwd_transactions") == 298
    assert seeded_repo.table_count("dws_daily_transaction_summary") == 32
    assert seeded_repo.table_count("dws_user_transaction_stats") == 41
    assert seeded_repo.table_count("ads_daily_transaction_summary") == 28
    assert seeded_repo.table_count("ads_user_transaction_stats") == 40
    schemas = seeded_repo.list_table_schemas()
    assert len(schemas) == 10
    assert {schema.layer for schema in schemas} == {"ods", "dwd", "dws", "ads"}
    txn_schema = seeded_repo.get_table_schema("ods_transactions")
    assert txn_schema.primary_key == "transaction_id"
    assert any(column.name == "amount" for column in txn_schema.columns)


def test_seeded_run_hits_every_fault_class(seeded_repo):
    run = FinancialQualityEngine(seeded_repo).run(trigger="manual")
    by_rule = {result.rule_id: result for result in run.results}

    expected = {
        "FIN-TYP-002": ["TXN000012"],
        "FIN-PK-003": ["TXN000001"],
        "FIN-NN-004": ["TXN000011"],
        "FIN-RNG-005": ["TXN000013"],
        "FIN-RNG-006": ["TXN000014"],
        "FIN-ENM-007": ["TXN000015"],
        "FIN-ENM-008": ["TXN000016"],
        "FIN-FK-009": ["TXN000017"],
        "FIN-FK-010": ["TXN000018"],
        "FIN-SCD-013": ["U0002"],
        "FIN-SCD-014": ["U0004:1"],
        "FIN-SCD-015": ["U0003:1"],
        "FIN-ACC-016": ["A0060"],
    }
    for rule_id, keys in expected.items():
        assert by_rule[rule_id].status == "FAIL", rule_id
        assert by_rule[rule_id].failed_record_keys == keys, rule_id

    assert by_rule["FIN-SCH-001"].status == "PASS"
    assert by_rule["FIN-FRE-011"].status == "FAIL"
    assert by_rule["FIN-VOL-012"].status == "FAIL"
    assert by_rule["FIN-XCHK-101"].status == "FAIL"
    assert by_rule["FIN-XCHK-102"].status == "FAIL"
    assert by_rule["FIN-XCHK-103"].status == "PASS"
    assert by_rule["FIN-XCHK-104"].status == "PASS"
    assert by_rule["FIN-XCHK-105"].status == "FAIL"
    assert by_rule["FIN-XCHK-106"].status == "FAIL"
    assert by_rule["FIN-XCHK-107"].status == "FAIL"
    assert by_rule["FIN-XCHK-108"].status == "FAIL"


def test_aggregate_rules_report_evidence(seeded_repo):
    run = FinancialQualityEngine(seeded_repo).run()
    by_rule = {result.rule_id: result for result in run.results}

    freshness = by_rule["FIN-FRE-011"]
    assert freshness.evidence["age_hours"] > 24
    assert freshness.evidence["latest_transaction_time"] == "2026-08-06T23:59:00"
    assert freshness.failed_record_keys == []
    assert freshness.failed_count == 1

    volume = by_rule["FIN-VOL-012"]
    assert volume.evidence["latest_count"] == 18
    assert volume.evidence["baseline_days"] == 7
    assert volume.evidence["ratio"] < 0.7
    assert volume.failed_count == 1


def test_score_status_and_abnormal_count(seeded_repo):
    run = FinancialQualityEngine(seeded_repo).run()

    assert run.status == "FAIL"
    assert run.quality_score == 13
    assert run.abnormal_record_count == 22
    assert run.total_rules == 24
    assert run.passed_rules == 3
    assert run.failed_rules == 21
    assert run.skipped_rules == 0
    assert run.error_rules == 0
    assert run.layer_scores == {"ads": 0, "dwd": 0, "dws": 100, "ods": 11}


def test_results_are_deterministic(seeded_repo):
    engine = FinancialQualityEngine(seeded_repo)
    first = engine.run()
    second = engine.run()

    def signature(run):
        return [
            (
                result.rule_id,
                result.status,
                result.checked_count,
                result.failed_count,
                result.failed_record_keys,
                result.evidence,
            )
            for result in run.results
        ]

    assert signature(first) == signature(second)
    assert first.run_id != second.run_id


def test_disabled_rule_is_skipped(seeded_repo):
    set_rule_enabled("FIN-PK-003", False)
    try:
        run = FinancialQualityEngine(seeded_repo).run(rule_ids=["FIN-PK-003"])
    finally:
        reset_rule_overrides()

    assert run.total_rules == 1
    assert run.skipped_rules == 1
    assert run.passed_rules == 0
    assert run.quality_score == 100
    assert run.results[0].status == "SKIP"


def test_clean_fixture_passes_all_rules(empty_repo):
    clean_fixture(empty_repo)
    run = FinancialQualityEngine(empty_repo).run()

    assert run.status == "PASS"
    assert run.quality_score == 100
    assert run.abnormal_record_count == 0
    assert all(result.status == "PASS" for result in run.results), [
        (result.rule_id, result.status, result.evidence) for result in run.results if result.status != "PASS"
    ]


def test_schema_rule_detects_missing_column(empty_repo):
    with empty_repo.db.connection() as connection:
        connection.execute("ALTER TABLE ods_transactions DROP COLUMN currency")

    run = FinancialQualityEngine(empty_repo).run(
        tables=["ods_transactions"],
        rule_ids=["FIN-SCH-001"],
    )

    result = run.results[0]
    assert result.status == "FAIL"
    assert result.evidence["missing_columns"] == ["currency"]


def test_duplicate_primary_key_quarantines_both_rows(empty_repo):
    empty_repo.insert_rows(
        "ods_transactions",
        [transaction(1), transaction(1, updated_at="2026-08-08T10:01:00")],
    )

    run = FinancialQualityEngine(empty_repo).run(rule_ids=["FIN-PK-003"])
    result = run.results[0]

    assert result.status == "FAIL"
    assert result.checked_count == 2
    assert result.failed_count == 2
    assert result.failed_record_keys == ["T000001"]


def test_null_required_field_is_detected(empty_repo):
    empty_repo.insert_rows("ods_transactions", [transaction(1, user_id=None), transaction(2)])

    run = FinancialQualityEngine(empty_repo).run(rule_ids=["FIN-NN-004"])
    result = run.results[0]

    assert result.status == "FAIL"
    assert result.failed_record_keys == ["T000001"]
    assert result.evidence["sample_failures"][0]["missing_columns"] == "user_id"


def test_amount_range_and_type_rules(empty_repo):
    empty_repo.insert_rows(
        "ods_transactions",
        [
            transaction(1, amount=-5.0),
            transaction(2, amount=6_000_000.0),
            transaction(3, amount="abc"),
            transaction(4, amount=100.0),
        ],
    )

    run = FinancialQualityEngine(empty_repo).run(
        rule_ids=["FIN-RNG-005", "FIN-RNG-006", "FIN-TYP-002"],
    )
    by_rule = {result.rule_id: result for result in run.results}

    assert by_rule["FIN-RNG-005"].failed_record_keys == ["T000001"]
    assert by_rule["FIN-RNG-006"].failed_record_keys == ["T000002"]
    assert by_rule["FIN-TYP-002"].failed_record_keys == ["T000003"]
    assert by_rule["FIN-TYP-002"].evidence["sample_failures"][0]["amount_type"] == "text"


def test_foreign_key_rules(empty_repo):
    empty_repo.insert_rows(
        "ods_users",
        [
            {"user_id": "U1", "user_name": "User 1"},
            {"user_id": "U2", "user_name": "User 2"},
        ],
    )
    empty_repo.insert_rows(
        "ods_accounts",
        [
            {"account_id": "A1", "user_id": "U1"},
            {"account_id": "A2", "user_id": "U2"},
            {"account_id": "A9", "user_id": "U999"},
        ],
    )
    empty_repo.insert_rows(
        "ods_transactions",
        [
            transaction(1, user_id="U1", account_id="A1"),
            transaction(2, user_id="U999", account_id="A9"),
            transaction(3, user_id="U2", account_id="A1"),
        ],
    )

    run = FinancialQualityEngine(empty_repo).run(rule_ids=["FIN-FK-009", "FIN-FK-010"])
    by_rule = {result.rule_id: result for result in run.results}

    assert by_rule["FIN-FK-009"].failed_record_keys == ["T000002"]
    assert by_rule["FIN-FK-010"].failed_record_keys == ["T000003"]
    assert by_rule["FIN-FK-010"].evidence["sample_failures"][0]["account_owner"] == "U1"


def test_scd2_rules(empty_repo):
    empty_repo.insert_rows(
        "dwd_users",
        [
            {"user_id": "U1", "valid_from": "2025-01-01T00:00:00", "valid_to": None, "is_current": 1, "version": 1},
            {"user_id": "U2", "valid_from": "2025-01-01T00:00:00", "valid_to": "2026-01-01T00:00:00", "is_current": 1, "version": 1},
            {"user_id": "U2", "valid_from": "2026-01-01T00:00:00", "valid_to": None, "is_current": 1, "version": 2},
            {"user_id": "U3", "valid_from": "2025-01-01T00:00:00", "valid_to": "2026-03-01T00:00:00", "is_current": 0, "version": 1},
            {"user_id": "U3", "valid_from": "2026-01-01T00:00:00", "valid_to": None, "is_current": 1, "version": 2},
            {"user_id": "U4", "valid_from": "2026-05-01T00:00:00", "valid_to": "2026-01-01T00:00:00", "is_current": 1, "version": 1},
        ],
    )

    run = FinancialQualityEngine(empty_repo).run(
        rule_ids=["FIN-SCD-013", "FIN-SCD-014", "FIN-SCD-015"],
    )
    by_rule = {result.rule_id: result for result in run.results}

    assert by_rule["FIN-SCD-013"].failed_record_keys == ["U2"]
    assert by_rule["FIN-SCD-014"].failed_record_keys == ["U4:1"]
    assert by_rule["FIN-SCD-015"].failed_record_keys == ["U3:1"]


def test_account_rule(empty_repo):
    empty_repo.insert_rows(
        "ods_accounts",
        [
            {"account_id": "A1", "user_id": "U1", "status": "LOCKED", "balance": 10.0},
            {"account_id": "A2", "user_id": "U2", "status": "ACTIVE", "balance": -1.0},
            {"account_id": "A3", "user_id": "U3", "status": "ACTIVE", "balance": 1.0},
        ],
    )

    run = FinancialQualityEngine(empty_repo).run(rule_ids=["FIN-ACC-016"])
    result = run.results[0]

    assert result.failed_record_keys == ["A1", "A2"]
    assert result.checked_count == 3


def test_unknown_table_and_rule_are_rejected(seeded_repo):
    engine = FinancialQualityEngine(seeded_repo)
    with pytest.raises(ValueError, match="Unknown finance table"):
        engine.run(tables=["ods_missing"])
    with pytest.raises(ValueError, match="Unknown or out-of-scope rule"):
        engine.run(rule_ids=["FIN-NOT-EXIST"])


def test_read_only_query_guard(seeded_repo):
    with pytest.raises(ValueError, match="Only read-only"):
        seeded_repo.query("DELETE FROM ods_transactions")

    with pytest.raises(sqlite3.OperationalError):
        with seeded_repo.db.connection(read_only=True) as connection:
            connection.execute("DELETE FROM ods_transactions")


def test_sql_catalog_covers_all_non_schema_rules():
    from app.quality_rules import all_rules

    for rule in all_rules():
        if rule.rule_id == "FIN-SCH-001" or rule.rule_type.value == "cross_table":
            continue
        assert rule.rule_id in SQL_CHECKS, rule.rule_id
