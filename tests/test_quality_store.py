from __future__ import annotations

from app.financial_checks import FinancialQualityEngine
from app.financial_data import FinanceRepository
from app.quality_rules import get_rule


def test_quality_run_persists_across_repository_instances(seeded_repo, finance_db_path):
    run = FinancialQualityEngine(seeded_repo).run()
    stored = seeded_repo.persist_quality_run(run)

    assert stored.quarantine_record_count == 28
    assert stored.run_id.startswith("finrun_")

    reopened = FinanceRepository(db_path=finance_db_path, auto_seed=False)
    loaded = reopened.get_quality_run(stored.run_id)

    assert loaded is not None
    assert loaded.run_id == stored.run_id
    assert loaded.status == "FAIL"
    assert loaded.quality_score == 13
    assert loaded.abnormal_record_count == 22
    assert loaded.quarantine_record_count == 28
    assert loaded.total_rules == 24
    assert len(loaded.results) == 24
    assert loaded.layer_scores == {"ads": 0, "dwd": 0, "dws": 100, "ods": 11}
    by_rule = {result.rule_id: result for result in loaded.results}
    assert by_rule["FIN-PK-003"].failed_record_keys == ["TXN000001"]
    assert by_rule["FIN-XCHK-108"].failed_record_keys == ["2026-08-05"]
    assert by_rule["FIN-XCHK-103"].status == "PASS"


def test_quality_run_listing_filters(seeded_repo):
    run = FinancialQualityEngine(seeded_repo).run()
    seeded_repo.persist_quality_run(run)

    summaries = seeded_repo.list_quality_runs()
    assert len(summaries) == 1
    assert summaries[0].run_id == run.run_id
    assert summaries[0].quarantine_record_count == 28
    assert summaries[0].status == "FAIL"

    assert len(seeded_repo.list_quality_runs(status="FAIL")) == 1
    assert seeded_repo.list_quality_runs(status="PASS") == []
    assert len(seeded_repo.list_quality_runs(table_name="ods_transactions")) == 1
    assert seeded_repo.list_quality_runs(table_name="dwd_accounts") == []
    assert seeded_repo.get_quality_run("finrun_missing") is None


def test_rule_enabled_state_persists_and_participates_in_runs(seeded_repo, finance_db_path):
    seeded_repo.set_rule_enabled("FIN-PK-003", False)

    reopened = FinanceRepository(db_path=finance_db_path, auto_seed=False)
    assert get_rule("FIN-PK-003").enabled is False
    assert reopened.set_rule_enabled("FIN-PK-003", True).enabled is True
    assert get_rule("FIN-PK-003").enabled is True

    reopened.set_rule_enabled("FIN-PK-003", False)
    run = FinancialQualityEngine(reopened).run(rule_ids=["FIN-PK-003"])
    assert run.results[0].status == "SKIP"
    assert reopened.persist_quality_run(run).quarantine_record_count == 0
