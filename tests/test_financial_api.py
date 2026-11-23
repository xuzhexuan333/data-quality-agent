from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_and_legacy_dataset_catalog_unchanged(finance_db_path):
    assert client.get("/health").json() == {"status": "ok", "service": "data-quality-agent"}

    response = client.get("/datasets")
    assert response.status_code == 200
    assert len(response.json()) == 3


def test_finance_catalog_lists_all_tables(finance_db_path):
    response = client.get("/finance/catalog")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 10
    assert {table["layer"] for table in payload} == {"ods", "dwd", "dws", "ads"}

    dwd = client.get("/finance/catalog?layer=dwd").json()
    assert {table["table_name"] for table in dwd} == {"dwd_users", "dwd_accounts", "dwd_transactions"}

    ads = client.get("/finance/catalog?layer=ads").json()
    assert {table["table_name"] for table in ads} == {
        "ads_daily_transaction_summary",
        "ads_user_transaction_stats",
    }

    assert client.get("/finance/catalog?layer=missing").status_code == 404


def test_finance_table_schema_and_profile(finance_db_path):
    schema = client.get("/finance/tables/ods_transactions/schema")
    assert schema.status_code == 200
    payload = schema.json()
    assert payload["primary_key"] == "transaction_id"
    assert payload["row_count"] == 299
    assert any(column["name"] == "amount" for column in payload["columns"])

    profile = client.get("/finance/tables/ods_transactions/profile")
    assert profile.status_code == 200
    profile_payload = profile.json()
    assert profile_payload["row_count"] == 299
    assert profile_payload["layer"] == "ods"

    assert client.get("/finance/tables/not_a_table/schema").status_code == 404
    assert client.get("/finance/tables/not_a_table/profile").status_code == 404


def test_finance_rules_listing_and_filtering(finance_db_path):
    response = client.get("/finance/rules")
    assert response.status_code == 200
    rules = response.json()
    assert len(rules) == 24
    assert any(rule["rule_id"] == "FIN-PK-003" for rule in rules)

    transaction_rules = client.get("/finance/rules?table_name=ods_transactions").json()
    assert len(transaction_rules) == 12
    assert all(rule["table_name"] == "ods_transactions" for rule in transaction_rules)

    scd2_rules = client.get("/finance/rules?rule_type=scd2").json()
    assert {rule["rule_id"] for rule in scd2_rules} == {"FIN-SCD-013", "FIN-SCD-014", "FIN-SCD-015"}

    cross_rules = client.get("/finance/rules?rule_type=cross_table").json()
    assert len(cross_rules) == 8
    assert {"FIN-XCHK-101", "FIN-XCHK-108"} <= {rule["rule_id"] for rule in cross_rules}

    assert client.get("/finance/rules?rule_type=not_a_type").status_code == 422


def test_finance_rule_can_be_disabled_and_skipped(finance_db_path):
    response = client.patch("/finance/rules/FIN-PK-003", json={"enabled": False})
    assert response.status_code == 200
    assert response.json()["enabled"] is False

    run = client.post(
        "/finance/quality-runs",
        json={"rule_ids": ["FIN-PK-003"], "trigger": "manual"},
    )
    assert run.status_code == 200
    payload = run.json()
    assert payload["total_rules"] == 1
    assert payload["skipped_rules"] == 1
    assert payload["results"][0]["status"] == "SKIP"

    assert client.patch("/finance/rules/NOT-A-RULE", json={"enabled": False}).status_code == 404


def test_finance_quality_run_round_trip(finance_db_path):
    response = client.post("/finance/quality-runs", json={"trigger": "manual"})
    assert response.status_code == 200
    run = response.json()

    assert run["status"] == "FAIL"
    assert run["quality_score"] == 13
    assert run["abnormal_record_count"] == 22
    assert run["quarantine_record_count"] == 28
    assert run["total_rules"] == 24
    assert len(run["results"]) == 24
    assert {result["rule_id"] for result in run["results"]} >= {
        "FIN-SCH-001",
        "FIN-PK-003",
        "FIN-SCD-015",
        "FIN-XCHK-101",
        "FIN-XCHK-108",
    }

    detail = client.get(f"/finance/quality-runs/{run['run_id']}")
    assert detail.status_code == 200
    assert detail.json()["run_id"] == run["run_id"]

    listing = client.get("/finance/quality-runs").json()
    assert listing[0]["run_id"] == run["run_id"]
    assert listing[0]["status"] == "FAIL"

    failed_only = client.get("/finance/quality-runs?status=FAIL").json()
    assert len(failed_only) == 1
    assert client.get("/finance/quality-runs?status=NOPE").status_code == 422
    assert client.get("/finance/quality-runs?table=ods_transactions").status_code == 200
    assert client.get("/finance/quality-runs?table=nope").status_code == 404
    assert client.get("/finance/quality-runs/finrun_missing").status_code == 404


def test_finance_quality_run_rejects_unknown_scope(finance_db_path):
    unknown_table = client.post("/finance/quality-runs", json={"tables": ["ods_missing"]})
    assert unknown_table.status_code == 404
    assert "Unknown finance table" in unknown_table.json()["detail"]

    unknown_rule = client.post("/finance/quality-runs", json={"rule_ids": ["FIN-NOT-EXIST"]})
    assert unknown_rule.status_code == 404
    assert "Unknown or out-of-scope rule" in unknown_rule.json()["detail"]


def test_finance_consistency_endpoint(finance_db_path):
    response = client.get("/finance/consistency")
    assert response.status_code == 200
    payload = response.json()

    assert payload["status"] == "FAIL"
    assert payload["check_count"] == 8
    assert payload["passed_count"] == 2
    assert payload["failed_count"] == 6
    assert str(payload["date_from"]) == "2026-07-30"
    assert str(payload["date_to"]) == "2026-08-06"
    checks = {check["rule_id"]: check for check in payload["checks"]}
    assert checks["FIN-XCHK-103"]["status"] == "PASS"
    assert checks["FIN-XCHK-105"]["status"] == "FAIL"
    assert checks["FIN-XCHK-108"]["evidence"]["missing_dates"] == ["2026-08-05"]

    ranged = client.get("/finance/consistency?date_from=2026-08-01&date_to=2026-08-06")
    assert ranged.status_code == 200
    assert str(ranged.json()["date_from"]) == "2026-08-01"
    assert client.get("/finance/consistency?date_from=2026-08-06&date_to=2026-08-01").status_code == 422


def test_finance_lineage_endpoints(finance_db_path):
    response = client.get("/finance/lineage")
    assert response.status_code == 200
    payload = response.json()
    assert payload["layers"] == ["ods", "dwd", "dws", "ads"]
    assert len(payload["nodes"]) == 10
    assert len(payload["edges"]) == 8

    impact = client.get("/finance/lineage/impact?table=ods_transactions")
    assert impact.status_code == 200
    impact_payload = impact.json()
    assert impact_payload["severity"] == "CRITICAL"
    assert "ads_daily_transaction_summary" in impact_payload["downstream_tables"]
    assert "FIN-XCHK-101" in impact_payload["affected_rules"]

    assert client.get("/finance/lineage/impact?table=missing").status_code == 404


def test_finance_quarantine_api_and_csv(finance_db_path):
    run = client.post("/finance/quality-runs", json={"trigger": "manual"}).json()
    assert run["quarantine_record_count"] == 28

    response = client.get("/finance/quarantine")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 28
    assert payload["limit"] == 50
    assert len(payload["items"]) == 28
    first = payload["items"][0]
    assert first["run_id"] == run["run_id"]
    assert first["status"] == "OPEN"
    assert first["record"]

    filtered = client.get("/finance/quarantine?table=ods_transactions&rule_id=FIN-PK-003")
    assert filtered.status_code == 200
    filtered_payload = filtered.json()
    assert filtered_payload["total"] == 1
    assert filtered_payload["items"][0]["record_key"] == "TXN000001"
    assert filtered_payload["items"][0]["layer"] == "ods"
    record_id = filtered_payload["items"][0]["id"]
    single = client.get(f"/finance/quarantine/{record_id}")
    assert single.status_code == 200
    assert single.json()["record_key"] == "TXN000001"
    assert client.get("/finance/quarantine/999999").status_code == 404

    page = client.get("/finance/quarantine?limit=5&offset=5").json()
    assert page["total"] == 28
    assert len(page["items"]) == 5
    assert page["offset"] == 5

    assert client.get("/finance/quarantine?table=missing").status_code == 404
    assert client.get("/finance/quarantine?severity=NOPE").status_code == 422
    assert client.get("/finance/quarantine?status=NOPE").status_code == 422
    assert client.get("/finance/quarantine/export.csv?severity=NOPE").status_code == 422

    csv_response = client.get("/finance/quarantine/export.csv")
    assert csv_response.status_code == 200
    assert csv_response.headers["content-type"].startswith("text/csv")
    assert "attachment; filename=\"quarantine.csv\"" in csv_response.headers["content-disposition"]
    lines = csv_response.text.splitlines()
    assert lines[0].startswith("id,run_id,rule_id")
    assert any("TXN000001" in line for line in lines[1:])

    record_id = first["id"]
    updated = client.patch(f"/finance/quarantine/{record_id}", json={"status": "ACKNOWLEDGED"})
    assert updated.status_code == 200
    assert updated.json()["status"] == "ACKNOWLEDGED"

    acknowledged = client.get("/finance/quarantine?status=ACKNOWLEDGED").json()
    assert acknowledged["total"] == 1
    assert acknowledged["items"][0]["id"] == record_id
    assert client.patch("/finance/quarantine/999999", json={"status": "IGNORED"}).status_code == 404


def test_rule_state_persists_across_api_reset(finance_db_path):
    from app.financial_api import reset_finance_state

    assert client.patch("/finance/rules/FIN-PK-003", json={"enabled": False}).status_code == 200
    reset_finance_state()

    rules = client.get("/finance/rules").json()
    disabled = next(rule for rule in rules if rule["rule_id"] == "FIN-PK-003")
    assert disabled["enabled"] is False

    run = client.post("/finance/quality-runs", json={"rule_ids": ["FIN-PK-003"]}).json()
    assert run["results"][0]["status"] == "SKIP"


def test_financial_agent_query_and_logs(finance_db_path):
    response = client.post("/finance/agent/query", json={"question": "分析金融交易数据质量"})
    assert response.status_code == 200
    report = response.json()

    assert report["status"] == "DEGRADED"
    assert report["llm_enabled"] is False
    assert report["fallback_status"] == "llm_disabled"
    assert report["agent_run_id"].startswith("finagent_")
    assert report["quality_run"]["quality_score"] == 13
    assert report["quality_run"]["quarantine_record_count"] == 28
    assert report["verification"]["passed"] is True
    assert report["suggestions"]
    assert all(suggestion["read_only"] is True for suggestion in report["suggestions"])
    tool_names = [call["tool_name"] for call in report["tool_calls"]]
    assert "run_quality_checks" in tool_names
    assert "generate_quality_report" in tool_names

    detail = client.get(f"/finance/agent/runs/{report['agent_run_id']}")
    assert detail.status_code == 200
    assert detail.json()["agent_run_id"] == report["agent_run_id"]

    runs = client.get("/finance/agent/runs").json()
    assert len(runs) == 1
    assert runs[0]["agent_run_id"] == report["agent_run_id"]
    assert runs[0]["quality_run_id"] == report["quality_run"]["run_id"]

    assert client.get("/finance/agent/runs?status=DEGRADED").json()[0]["agent_run_id"] == report["agent_run_id"]
    assert client.get("/finance/agent/runs?status=NOPE").status_code == 422
    assert client.get("/finance/agent/runs/finagent_missing").status_code == 404

    missing_run = client.post("/finance/agent/query", json={"question": "检查", "run_id": "finrun_missing"})
    assert missing_run.status_code == 404
