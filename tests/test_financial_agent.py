from __future__ import annotations

from app.financial_agent import FinancialAgent


class FakeSettings:
    api_key = "test-key"
    base_url = "http://example.test/v1"
    model = "fake-model"
    timeout_seconds = 1
    max_retries = 0


class FakeAdvisor:
    enabled = True
    settings = FakeSettings()

    def __init__(self, responses):
        self.responses = responses
        self.seen_tools = []

    def post_chat_completion(self, body):
        self.seen_tools.append([tool["function"]["name"] for tool in body.get("tools", [])])
        return self.responses.pop(0), 1


class RaisingAdvisor:
    enabled = True
    settings = FakeSettings()

    def post_chat_completion(self, _body):
        raise RuntimeError("provider unavailable")


def test_agent_falls_back_to_deterministic_without_llm(seeded_repo):
    report = FinancialAgent().run("分析金融交易数据质量", seeded_repo)

    assert report.status == "DEGRADED"
    assert report.llm_enabled is False
    assert report.fallback_status == "llm_disabled"
    assert report.quality_run is not None
    assert report.quality_run.quality_score == 13
    assert report.consistency is not None
    assert report.consistency.failed_count == 6
    assert report.suggestions
    assert all(suggestion.read_only for suggestion in report.suggestions)
    assert report.verification.passed is True
    assert "FIN-PK-003" in report.final_answer
    assert report.quality_run.run_id in report.citations

    tool_names = [call.tool_name for call in report.tool_calls]
    assert tool_names[:2] == ["run_quality_checks", "analyze_failed_records"]
    assert "generate_quality_report" in tool_names
    assert "compare_table_counts" in tool_names
    assert "detect_data_drift" in tool_names
    assert "suggest_data_fix" in tool_names


def test_agent_llm_tool_loop_attaches_report_and_verifies(seeded_repo):
    responses = [
        {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "get_table_schema",
                                    "arguments": '{"table":"ods_transactions"}',
                                },
                            },
                            {
                                "id": "call_2",
                                "type": "function",
                                "function": {
                                    "name": "run_quality_checks",
                                    "arguments": "{}",
                                },
                            },
                        ],
                    }
                }
            ],
            "usage": {"total_tokens": 42},
        },
        {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "检测发现 FIN-PK-003 等规则失败，需按工具证据处理。",
                    }
                }
            ],
            "usage": {"total_tokens": 12},
        },
    ]
    advisor = FakeAdvisor(responses)
    report = FinancialAgent(advisor=advisor).run("检查交易质量", seeded_repo)

    assert advisor.seen_tools
    assert len(advisor.seen_tools[0]) == 8
    assert report.status == "FAIL"
    assert report.llm_enabled is True
    assert report.model == "fake-model"
    assert report.quality_run is not None
    assert report.quality_run.run_id in report.citations
    assert report.tokens["total_tokens"] == 54
    assert report.verification.passed is True

    tool_names = [call.tool_name for call in report.tool_calls]
    assert tool_names[:2] == ["get_table_schema", "run_quality_checks"]
    assert "analyze_failed_records" in tool_names
    assert "generate_quality_report" in tool_names
    assert "suggest_data_fix" in tool_names


def test_agent_llm_error_degrades_to_deterministic(seeded_repo):
    report = FinancialAgent(advisor=RaisingAdvisor()).run("检查交易质量", seeded_repo)

    assert report.status == "DEGRADED"
    assert report.llm_enabled is False
    assert report.fallback_status == "llm_error"
    assert "provider unavailable" in (report.error or "")
    assert report.quality_run is not None
    assert report.verification.passed is True
    assert report.final_answer


def test_agent_can_reuse_existing_run(seeded_repo):
    from app.financial_checks import FinancialQualityEngine

    existing = seeded_repo.persist_quality_run(FinancialQualityEngine(seeded_repo).run(rule_ids=["FIN-PK-003"]))
    report = FinancialAgent().run("复核这个运行", seeded_repo, run_id=existing.run_id)

    assert report.quality_run is not None
    assert report.quality_run.run_id == existing.run_id
    assert report.quality_run.total_rules == 1
    assert report.quality_run.results[0].status == "FAIL"


def test_agent_report_persists_across_repository_instances(seeded_repo, finance_db_path):
    from app.financial_data import FinanceRepository

    report = FinancialAgent().run("检查交易质量", seeded_repo)
    seeded_repo.save_agent_report(report)

    reopened = FinanceRepository(db_path=finance_db_path, auto_seed=False)
    stored = reopened.get_agent_report(report.agent_run_id)
    assert stored is not None
    assert stored.agent_run_id == report.agent_run_id
    assert stored.status == "DEGRADED"
    assert stored.quality_run is not None
    assert stored.quality_run.run_id == report.quality_run.run_id

    summaries = reopened.list_agent_runs()
    assert len(summaries) == 1
    assert summaries[0].agent_run_id == report.agent_run_id
    assert summaries[0].quality_run_id == report.quality_run.run_id
