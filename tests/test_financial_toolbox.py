from __future__ import annotations

from app.financial_agent import FinancialReportVerifier
from app.financial_toolbox import FinancialToolbox, TOOL_NAMES


def test_toolbox_exposes_exactly_the_eight_required_tools(seeded_repo):
    toolbox = FinancialToolbox(seeded_repo)
    schemas = toolbox.schemas()

    names = [schema["function"]["name"] for schema in schemas]
    assert names == list(TOOL_NAMES)
    assert set(names) == {
        "get_table_schema",
        "profile_dataset",
        "run_quality_checks",
        "compare_table_counts",
        "detect_data_drift",
        "analyze_failed_records",
        "generate_quality_report",
        "suggest_data_fix",
    }


def test_toolbox_schema_and_profile_tools(seeded_repo):
    toolbox = FinancialToolbox(seeded_repo)

    schema = toolbox.dispatch("get_table_schema", {"table": "ods_transactions"})
    assert schema["table_name"] == "ods_transactions"
    assert schema["primary_key"] == "transaction_id"
    assert schema["row_count"] == 299

    profile = toolbox.dispatch("profile_dataset", {"table": "ods_transactions"})
    assert profile["row_count"] == 299
    assert any(column["column"] == "amount" for column in profile["columns"])

    assert "error" in toolbox.dispatch("get_table_schema", {"table": "missing"})
    assert "error" in toolbox.dispatch("profile_dataset", {})
    assert "error" in toolbox.dispatch("unknown_tool", {})


def test_toolbox_quality_and_report_tools(seeded_repo):
    toolbox = FinancialToolbox(seeded_repo)

    run = toolbox.dispatch("run_quality_checks", {"tables": ["ods_transactions"]})
    assert run["status"] == "FAIL"
    assert run["quality_score"] == 11
    assert run["total_rules"] == 12
    assert run["quarantine_record_count"] == 9
    assert "FIN-PK-003" in run["failed_rule_ids"]

    report = toolbox.dispatch("generate_quality_report", {"run_id": run["run_id"]})
    assert report["run"]["run_id"] == run["run_id"]
    assert report["failed_rules"]
    assert report["consistency_summary"]["check_count"] == 8
    assert report["quarantine_record_count"] == 9


def test_toolbox_compare_counts_and_drift(seeded_repo):
    toolbox = FinancialToolbox(seeded_repo)

    comparison = toolbox.dispatch(
        "compare_table_counts",
        {"source_table": "ods_transactions", "target_table": "dwd_transactions"},
    )
    assert comparison["source_count"] == 299
    assert comparison["target_count"] == 298
    assert comparison["difference"] == 1
    assert comparison["status"] == "MISMATCH"

    dated = toolbox.dispatch(
        "compare_table_counts",
        {"source_table": "ods_transactions", "target_table": "dwd_transactions", "date": "2026-08-01"},
    )
    assert dated["date"] == "2026-08-01"
    assert dated["source_count"] == dated["target_count"]

    drift = toolbox.dispatch(
        "detect_data_drift",
        {"table": "ods_transactions", "column": "amount", "baseline_days": 7, "current_days": 1},
    )
    assert drift["kind"] == "numeric"
    assert drift["status"] in {"STABLE", "DRIFT"}
    assert "drift_score" in drift
    assert drift["baseline_rows"] > 0

    categorical = toolbox.dispatch(
        "detect_data_drift",
        {"table": "ods_transactions", "column": "status", "baseline_days": 7, "current_days": 1},
    )
    assert categorical["kind"] == "categorical"

    missing_date = toolbox.dispatch(
        "detect_data_drift",
        {"table": "dwd_users", "column": "status", "baseline_days": 7, "current_days": 1},
    )
    assert "error" in missing_date


def test_toolbox_analyze_and_suggest_tools(seeded_repo):
    toolbox = FinancialToolbox(seeded_repo)
    run = toolbox.dispatch("run_quality_checks", {})

    analysis = toolbox.dispatch("analyze_failed_records", {"run_id": run["run_id"], "limit": 3})
    assert analysis["total_quarantine_records"] == 28
    assert analysis["group_count"] > 0
    assert len(analysis["samples"]) == 3
    assert analysis["samples"][0]["record_preview"]
    assert analysis["unquarantined_failed_rules"]

    suggestion = toolbox.dispatch(
        "suggest_data_fix",
        {"rule_id": "FIN-XCHK-105", "run_id": run["run_id"]},
    )
    assert suggestion["read_only"] is True
    assert suggestion["rule_id"] == "FIN-XCHK-105"
    assert suggestion["suggested_actions"]
    assert suggestion["root_cause_candidates"]
    assert suggestion["forbidden"]

    unknown = toolbox.dispatch("suggest_data_fix", {"rule_id": "FIN-NOT-EXIST"})
    assert "error" in unknown


def test_report_verifier_rejects_fabricated_rule_citations(seeded_repo):
    from app.financial_agent import FinancialAgent

    report = FinancialAgent().run("检查", seeded_repo)
    verification = FinancialReportVerifier().verify(
        quality_run=report.quality_run,
        consistency=report.consistency,
        suggestions=report.suggestions,
        final_answer="发现 FIN-FAKE-999 异常。",
        citations=report.citations,
        tool_calls=report.tool_calls,
    )

    assert verification.passed is False
    assert any(issue.code == "unsupported_rule_claim" for issue in verification.issues)
