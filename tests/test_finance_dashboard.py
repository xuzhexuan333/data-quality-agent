from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_finance_dashboard_pages_render(finance_db_path):
    pages = {
        "/finance/dashboard": "金融数据质量总览",
        "/finance/dashboard/quality": "质量检测",
        "/finance/dashboard/quarantine": "异常数据隔离",
        "/finance/dashboard/consistency": "一致性",
        "/finance/dashboard/agent": "金融数据质量 Agent",
    }
    for path, title in pages.items():
        response = client.get(path)
        assert response.status_code == 200, path
        assert title in response.text, path
        assert "FINANCIAL DATA QUALITY" in response.text
        assert "/finance/dashboard/quality" in response.text
        assert "/dashboard" in response.text

    legacy = client.get("/dashboard")
    assert legacy.status_code == 200
    assert "Data Quality Agent" in legacy.text
    assert "Finance Dashboard" in legacy.text


def test_dashboard_summary_before_any_run(finance_db_path):
    summary = client.get("/finance/dashboard/summary").json()

    assert summary["latest_run"] is None
    assert summary["table_scores"] == {}
    assert summary["layer_scores"] == {}
    assert summary["rule_pass_rate"] == 0.0
    assert summary["trend"] == []
    assert summary["quarantine"]["total"] == 0
    assert summary["quarantine"]["open_count"] == 0
    assert summary["consistency"]["check_count"] == 8
    assert summary["consistency"]["status"] == "FAIL"
    assert client.get("/finance/dashboard/summary?trend_limit=0").status_code == 422


def test_dashboard_summary_after_quality_run(finance_db_path):
    run = client.post("/finance/quality-runs", json={"trigger": "manual"}).json()
    summary = client.get("/finance/dashboard/summary").json()

    assert summary["latest_run"]["run_id"] == run["run_id"]
    assert summary["latest_run"]["quality_score"] == 13
    assert summary["latest_run"]["quarantine_record_count"] == 28
    assert summary["rule_pass_rate"] == 0.125
    assert len(summary["table_scores"]) == 7
    assert summary["table_scores"]["dws_daily_transaction_summary"] == 100
    assert summary["layer_scores"] == {"ads": 0, "dwd": 0, "dws": 100, "ods": 11}
    assert summary["failed_by_severity"]["CRITICAL"] >= 1
    assert summary["failed_by_rule_type"]["cross_table"] == 6
    assert summary["quarantine"]["total"] == 28
    assert summary["quarantine"]["open_count"] == 28
    assert summary["quarantine"]["by_table"]["ods_transactions"] == 9
    assert summary["consistency"]["passed_count"] == 2
    assert summary["consistency"]["failed_count"] == 6
    assert len(summary["trend"]) == 1
    assert summary["trend"][0]["quality_score"] == 13


def test_dashboard_summary_trend_orders_runs_chronologically(finance_db_path):
    first = client.post("/finance/quality-runs", json={"trigger": "manual"}).json()
    second = client.post(
        "/finance/quality-runs",
        json={"trigger": "manual", "rule_ids": ["FIN-SCH-001"]},
    ).json()

    summary = client.get("/finance/dashboard/summary").json()
    assert len(summary["trend"]) == 2
    assert [point["run_id"] for point in summary["trend"]] == [first["run_id"], second["run_id"]]
    assert summary["latest_run"]["run_id"] == second["run_id"]
    assert summary["latest_run"]["quality_score"] == 100
