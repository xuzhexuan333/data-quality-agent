"""Static data lineage for the finance warehouse and impact analysis."""

from __future__ import annotations

from collections import deque

from app.financial_data import TABLES, FinanceRepository
from app.models import LineageEdge, LineageGraph, LineageImpact, LineageNode, Severity
from app.quality_rules import all_rules

LINEAGE_EDGES: tuple[LineageEdge, ...] = (
    LineageEdge(
        source_table="ods_users",
        target_table="dwd_users",
        transform="SCD Type 2 merge",
        sql_file="data/finance/sql/002_dwd.sql",
        description="User snapshots become versioned DWD history rows.",
    ),
    LineageEdge(
        source_table="ods_accounts",
        target_table="dwd_accounts",
        transform="clean and type-cast",
        sql_file="data/finance/sql/002_dwd.sql",
        description="Raw account rows are cleaned into the DWD account detail.",
    ),
    LineageEdge(
        source_table="ods_transactions",
        target_table="dwd_transactions",
        transform="de-duplicate by transaction_id",
        sql_file="data/finance/sql/002_dwd.sql",
        description="ODS transaction duplicates are removed while deriving DWD detail.",
    ),
    LineageEdge(
        source_table="dwd_transactions",
        target_table="dws_daily_transaction_summary",
        transform="daily aggregation",
        sql_file="data/finance/sql/003_dws.sql",
        description="DWD transactions are aggregated by date and currency.",
    ),
    LineageEdge(
        source_table="dwd_transactions",
        target_table="dws_user_transaction_stats",
        transform="user aggregation",
        sql_file="data/finance/sql/003_dws.sql",
        description="DWD transactions are aggregated by user.",
    ),
    LineageEdge(
        source_table="dwd_users",
        target_table="dws_user_transaction_stats",
        transform="user dimension join",
        sql_file="data/finance/sql/003_dws.sql",
        description="The user dimension supplies entity context for user statistics.",
    ),
    LineageEdge(
        source_table="dws_daily_transaction_summary",
        target_table="ads_daily_transaction_summary",
        transform="ADS daily publication",
        sql_file="data/finance/sql/004_ads.sql",
        description="DWS daily metrics are published to the application summary.",
    ),
    LineageEdge(
        source_table="dws_user_transaction_stats",
        target_table="ads_user_transaction_stats",
        transform="ADS user publication",
        sql_file="data/finance/sql/004_ads.sql",
        description="DWS user statistics are published to the application summary.",
    ),
)

SEVERITY_ORDER = {
    Severity.low: 1,
    Severity.medium: 2,
    Severity.high: 3,
    Severity.critical: 4,
}
SEVERITY_NAME = {value: key.value for key, value in SEVERITY_ORDER.items()}
_TABLE_ORDER = list(TABLES)


def _adjacency() -> dict[str, list[str]]:
    graph: dict[str, list[str]] = {table: [] for table in TABLES}
    for edge in LINEAGE_EDGES:
        graph.setdefault(edge.source_table, []).append(edge.target_table)
    return graph


def downstream_tables(table_name: str) -> list[str]:
    _require_table(table_name)
    graph = _adjacency()
    visited: set[str] = set()
    queue = deque(graph.get(table_name, []))
    while queue:
        current = queue.popleft()
        if current in visited:
            continue
        visited.add(current)
        queue.extend(graph.get(current, []))
    return [table for table in _TABLE_ORDER if table in visited]


def upstream_tables(table_name: str) -> list[str]:
    _require_table(table_name)
    reverse: dict[str, list[str]] = {table: [] for table in TABLES}
    for edge in LINEAGE_EDGES:
        reverse.setdefault(edge.target_table, []).append(edge.source_table)
    visited: set[str] = set()
    queue = deque(reverse.get(table_name, []))
    while queue:
        current = queue.popleft()
        if current in visited:
            continue
        visited.add(current)
        queue.extend(reverse.get(current, []))
    return [table for table in _TABLE_ORDER if table in visited]


def lineage_paths(source: str, target: str) -> list[list[str]]:
    _require_table(source)
    _require_table(target)
    if source == target:
        return [[source]]
    graph = _adjacency()
    paths: list[list[str]] = []

    def walk(node: str, path: list[str]) -> None:
        if node == target:
            paths.append(path)
            return
        for neighbour in graph.get(node, []):
            if neighbour in path:
                continue
            walk(neighbour, path + [neighbour])

    walk(source, [source])
    return paths


def build_lineage_graph(repository: FinanceRepository) -> LineageGraph:
    nodes = [
        LineageNode(
            table_name=meta.name,
            layer=meta.layer,
            description=meta.description,
            row_count=repository.table_count(meta.name),
        )
        for meta in TABLES.values()
    ]
    return LineageGraph(layers=["ods", "dwd", "dws", "ads"], nodes=nodes, edges=list(LINEAGE_EDGES))


def impact_for_table(repository: FinanceRepository, table_name: str) -> LineageImpact:
    _require_table(table_name)
    downstream = downstream_tables(table_name)
    affected_tables = [table_name, *downstream]
    affected_set = set(affected_tables)
    affected_rules = [rule.rule_id for rule in all_rules() if rule.table_name in affected_set]

    severity_value = 0
    for rule in all_rules():
        if rule.table_name in affected_set:
            severity_value = max(severity_value, SEVERITY_ORDER[rule.severity])
    severity = SEVERITY_NAME.get(severity_value, "LOW")

    paths = []
    for table in downstream:
        for path in lineage_paths(table_name, table):
            paths.append(path)
    paths = paths[:12]

    if downstream:
        summary = (
            f"{table_name} feeds {len(downstream)} downstream table(s): "
            f"{', '.join(downstream)}. A defect can affect {len(affected_rules)} quality rule(s)."
        )
    else:
        summary = f"{table_name} is a terminal table with no downstream finance tables."

    return LineageImpact(
        table_name=table_name,
        layer=TABLES[table_name].layer,
        severity=severity,  # type: ignore[arg-type]
        downstream_tables=downstream,
        affected_rules=affected_rules,
        lineage_paths=paths,
        summary=summary,
    )


def _require_table(table_name: str) -> None:
    if table_name not in TABLES:
        raise KeyError(f"Unknown finance table: {table_name}")
