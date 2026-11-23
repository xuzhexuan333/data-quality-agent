from __future__ import annotations

from datetime import date

import pytest

from app.consistency_checker import ConsistencyChecker


def test_seeded_consistency_report_has_expected_failures(seeded_repo):
    report = ConsistencyChecker(seeded_repo).run()
    by_rule = {check.rule_id: check for check in report.checks}

    assert report.status == "FAIL"
    assert report.check_count == 8
    assert report.passed_count == 2
    assert report.failed_count == 6
    assert report.error_count == 0
    assert str(report.date_from) == "2026-07-30"
    assert str(report.date_to) == "2026-08-06"

    assert by_rule["FIN-XCHK-101"].status == "FAIL"
    assert by_rule["FIN-XCHK-101"].evidence["failed_keys"] == ["2026-07-30|USD"]
    assert by_rule["FIN-XCHK-101"].metrics[0].difference == 1.0

    assert by_rule["FIN-XCHK-102"].status == "FAIL"
    assert by_rule["FIN-XCHK-102"].metrics[0].difference > 0

    assert by_rule["FIN-XCHK-103"].status == "PASS"
    assert by_rule["FIN-XCHK-103"].difference_count == 0
    assert by_rule["FIN-XCHK-104"].status == "PASS"

    ads_amount = by_rule["FIN-XCHK-105"]
    assert ads_amount.status == "FAIL"
    assert ads_amount.difference_count == 5
    assert "2026-08-05|CNY" in ads_amount.evidence["failed_keys"]
    assert "2026-08-06|CNY" in ads_amount.evidence["failed_keys"]
    assert any("状态筛选" in reason for difference in ads_amount.differences for reason in difference.reason_candidates)
    assert ads_amount.lineage_paths == [
        [
            "dwd_transactions",
            "dws_daily_transaction_summary",
            "ads_daily_transaction_summary",
        ]
    ]

    assert by_rule["FIN-XCHK-106"].status == "FAIL"
    assert by_rule["FIN-XCHK-107"].status == "FAIL"
    assert by_rule["FIN-XCHK-107"].evidence["failed_keys"] == ["U0001", "U0002"]

    partition = by_rule["FIN-XCHK-108"]
    assert partition.status == "FAIL"
    assert partition.evidence["missing_dates"] == ["2026-08-05"]
    assert partition.difference_count == 1


def test_consistency_date_range_is_applied(seeded_repo):
    report = ConsistencyChecker(seeded_repo).run(
        date_from=date(2026, 8, 1),
        date_to=date(2026, 8, 6),
    )

    assert report.date_from == date(2026, 8, 1)
    assert report.date_to == date(2026, 8, 6)
    assert report.check_count == 8
    by_rule = {check.rule_id: check for check in report.checks}
    for rule_id in ("FIN-XCHK-101", "FIN-XCHK-102", "FIN-XCHK-103", "FIN-XCHK-104", "FIN-XCHK-105", "FIN-XCHK-106"):
        assert by_rule[rule_id].compared_rows <= 24
    assert by_rule["FIN-XCHK-108"].compared_rows == 6

    with pytest.raises(ValueError, match="date_from"):
        ConsistencyChecker(seeded_repo).run(
            date_from=date(2026, 8, 6),
            date_to=date(2026, 8, 1),
        )


def test_check_rule_returns_a_single_check(seeded_repo):
    check = ConsistencyChecker(seeded_repo).check_rule("FIN-XCHK-108")

    assert check.rule_id == "FIN-XCHK-108"
    assert check.status == "FAIL"
    assert check.evidence["missing_dates"] == ["2026-08-05"]

    with pytest.raises(KeyError, match="Unknown consistency rule"):
        ConsistencyChecker(seeded_repo).check_rule("FIN-XCHK-999")


def test_clean_layers_pass_all_consistency_checks(empty_repo):
    empty_repo._build_derived_layers()
    empty_repo.insert_rows(
        "ods_transactions",
        [
            {"transaction_id": "T1", "user_id": "U1", "account_id": "A1", "amount": 100.0, "currency": "CNY", "status": "SUCCESS", "transaction_time": "2026-08-01T10:00:00"},
            {"transaction_id": "T2", "user_id": "U2", "account_id": "A2", "amount": 200.0, "currency": "CNY", "status": "SUCCESS", "transaction_time": "2026-08-01T11:00:00"},
        ],
    )
    empty_repo.insert_rows(
        "dwd_transactions",
        [
            {"transaction_id": "T1", "user_id": "U1", "account_id": "A1", "amount": 100.0, "currency": "CNY", "status": "SUCCESS", "transaction_time": "2026-08-01T10:00:00", "load_date": "2026-08-08"},
            {"transaction_id": "T2", "user_id": "U2", "account_id": "A2", "amount": 200.0, "currency": "CNY", "status": "SUCCESS", "transaction_time": "2026-08-01T11:00:00", "load_date": "2026-08-08"},
        ],
    )
    empty_repo.insert_rows(
        "dws_daily_transaction_summary",
        [
            {"summary_date": "2026-08-01", "currency": "CNY", "transaction_count": 2, "success_count": 2, "failed_count": 0, "refund_count": 0, "pending_count": 0, "total_amount": 300.0, "success_amount": 300.0, "updated_at": "2026-08-08T12:00:00Z"},
        ],
    )
    empty_repo.insert_rows(
        "dws_user_transaction_stats",
        [
            {"user_id": "U1", "transaction_count": 1, "success_count": 1, "total_amount": 100.0, "success_amount": 100.0, "last_transaction_at": "2026-08-01T10:00:00", "updated_at": "2026-08-08T12:00:00Z"},
            {"user_id": "U2", "transaction_count": 1, "success_count": 1, "total_amount": 200.0, "success_amount": 200.0, "last_transaction_at": "2026-08-01T11:00:00", "updated_at": "2026-08-08T12:00:00Z"},
        ],
    )
    empty_repo.insert_rows(
        "ads_daily_transaction_summary",
        [
            {"report_date": "2026-08-01", "currency": "CNY", "transaction_count": 2, "total_amount": 300.0, "avg_amount": 150.0, "success_rate": 1.0, "updated_at": "2026-08-08T12:00:00Z"},
        ],
    )
    empty_repo.insert_rows(
        "ads_user_transaction_stats",
        [
            {"user_id": "U1", "transaction_count": 1, "total_amount": 100.0, "user_rank": 2, "updated_at": "2026-08-08T12:00:00Z"},
            {"user_id": "U2", "transaction_count": 1, "total_amount": 200.0, "user_rank": 1, "updated_at": "2026-08-08T12:00:00Z"},
        ],
    )

    report = ConsistencyChecker(empty_repo).run()

    assert report.status == "PASS"
    assert report.passed_count == 8
    assert report.failed_count == 0
    assert all(check.status == "PASS" for check in report.checks), [
        (check.rule_id, check.differences) for check in report.checks if check.status != "PASS"
    ]
