from __future__ import annotations

import pytest

from app.data_lineage import (
    build_lineage_graph,
    downstream_tables,
    impact_for_table,
    lineage_paths,
    upstream_tables,
)


def test_lineage_graph_covers_all_layers(seeded_repo):
    graph = build_lineage_graph(seeded_repo)

    assert graph.layers == ["ods", "dwd", "dws", "ads"]
    assert len(graph.nodes) == 10
    assert len(graph.edges) == 8
    assert {node.table_name for node in graph.nodes} == {
        "ods_users",
        "ods_accounts",
        "ods_transactions",
        "dwd_users",
        "dwd_accounts",
        "dwd_transactions",
        "dws_daily_transaction_summary",
        "dws_user_transaction_stats",
        "ads_daily_transaction_summary",
        "ads_user_transaction_stats",
    }
    assert all(edge.source_table in {node.table_name for node in graph.nodes} for edge in graph.edges)
    assert all(edge.target_table in {node.table_name for node in graph.nodes} for edge in graph.edges)


def test_upstream_and_downstream_walks(seeded_repo):
    assert downstream_tables("ods_transactions") == [
        "dwd_transactions",
        "dws_daily_transaction_summary",
        "dws_user_transaction_stats",
        "ads_daily_transaction_summary",
        "ads_user_transaction_stats",
    ]
    assert upstream_tables("ads_daily_transaction_summary") == [
        "ods_transactions",
        "dwd_transactions",
        "dws_daily_transaction_summary",
    ]
    assert downstream_tables("ads_user_transaction_stats") == []
    assert lineage_paths("ods_transactions", "ads_daily_transaction_summary") == [
        [
            "ods_transactions",
            "dwd_transactions",
            "dws_daily_transaction_summary",
            "ads_daily_transaction_summary",
        ]
    ]

    with pytest.raises(KeyError, match="Unknown finance table"):
        downstream_tables("missing_table")


def test_lineage_impact_for_source_and_terminal_tables(seeded_repo):
    source_impact = impact_for_table(seeded_repo, "ods_transactions")
    assert source_impact.severity == "CRITICAL"
    assert "ads_daily_transaction_summary" in source_impact.downstream_tables
    assert "FIN-XCHK-101" in source_impact.affected_rules
    assert source_impact.lineage_paths
    assert "downstream table" in source_impact.summary

    terminal_impact = impact_for_table(seeded_repo, "ads_user_transaction_stats")
    assert terminal_impact.downstream_tables == []
    assert terminal_impact.affected_rules == ["FIN-XCHK-107"]
    assert terminal_impact.severity == "HIGH"
    assert "terminal table" in terminal_impact.summary

    with pytest.raises(KeyError, match="Unknown finance table"):
        impact_for_table(seeded_repo, "missing_table")
