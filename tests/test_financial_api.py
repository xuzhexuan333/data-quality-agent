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
    assert len(payload) == 6
    assert {table["layer"] for table in payload} == {"ods", "dwd"}

    dwd = client.get("/finance/catalog?layer=dwd").json()
    assert {table["table_name"] for table in dwd} == {"dwd_users", "dwd_accounts", "dwd_transactions"}

    assert client.get("/finance/catalog?layer=ads").status_code == 404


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
    assert len(rules) == 16
    assert any(rule["rule_id"] == "FIN-PK-003" for rule in rules)

    transaction_rules = client.get("/finance/rules?table_name=ods_transactions").json()
    assert len(transaction_rules) == 12
    assert all(rule["table_name"] == "ods_transactions" for rule in transaction_rules)

    scd2_rules = client.get("/finance/rules?rule_type=scd2").json()
    assert {rule["rule_id"] for rule in scd2_rules} == {"FIN-SCD-013", "FIN-SCD-014", "FIN-SCD-015"}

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
    assert run["quality_score"] == 9
    assert run["abnormal_record_count"] == 13
    assert run["total_rules"] == 16
    assert len(run["results"]) == 16
    assert {result["rule_id"] for result in run["results"]} >= {
        "FIN-SCH-001",
        "FIN-PK-003",
        "FIN-SCD-015",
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
