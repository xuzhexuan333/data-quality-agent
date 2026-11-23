"""Typed rule catalog for the Phase 1 financial data-quality engine."""

from __future__ import annotations

import threading

from app.models import QualityRule, RuleType, Severity


DEFAULT_RULES: tuple[QualityRule, ...] = (
    QualityRule(
        rule_id="FIN-SCH-001",
        rule_name="ODS transaction required columns",
        table_name="ods_transactions",
        column_name=None,
        rule_type=RuleType.schema,
        severity=Severity.critical,
        threshold={
            "required_columns": [
                "transaction_id",
                "user_id",
                "account_id",
                "amount",
                "currency",
                "status",
                "transaction_time",
            ]
        },
        description="The ODS transaction table must expose every contract column used by downstream transforms.",
    ),
    QualityRule(
        rule_id="FIN-TYP-002",
        rule_name="Transaction amount and timestamp are type-correct",
        table_name="ods_transactions",
        column_name="amount",
        rule_type=RuleType.schema,
        severity=Severity.high,
        threshold={"columns": ["amount", "transaction_time"]},
        description="amount must be numeric and transaction_time must parse as an ISO timestamp.",
    ),
    QualityRule(
        rule_id="FIN-PK-003",
        rule_name="Transaction primary key is unique",
        table_name="ods_transactions",
        column_name="transaction_id",
        rule_type=RuleType.unique,
        severity=Severity.critical,
        threshold={"duplicate_count": 0},
        description="transaction_id must uniquely identify one transaction in the ODS snapshot.",
    ),
    QualityRule(
        rule_id="FIN-NN-004",
        rule_name="Required transaction fields are not null",
        table_name="ods_transactions",
        column_name=None,
        rule_type=RuleType.not_null,
        severity=Severity.high,
        threshold={"required_columns": ["transaction_id", "user_id", "account_id", "amount", "status"]},
        description="Transactions without identity, owner, account, amount, or status cannot be published.",
    ),
    QualityRule(
        rule_id="FIN-RNG-005",
        rule_name="Transaction amount is positive",
        table_name="ods_transactions",
        column_name="amount",
        rule_type=RuleType.range,
        severity=Severity.high,
        threshold={"operator": ">", "value": 0},
        description="Negative transaction amounts must be modeled as refund events, not negative facts.",
    ),
    QualityRule(
        rule_id="FIN-RNG-006",
        rule_name="Transaction amount is below the business ceiling",
        table_name="ods_transactions",
        column_name="amount",
        rule_type=RuleType.range,
        severity=Severity.medium,
        threshold={"operator": "<=", "value": 5_000_000},
        description="Amounts above the warehouse ceiling require manual review before publication.",
    ),
    QualityRule(
        rule_id="FIN-ENM-007",
        rule_name="Transaction status is a valid enum",
        table_name="ods_transactions",
        column_name="status",
        rule_type=RuleType.enum,
        severity=Severity.high,
        threshold={"allowed_values": ["SUCCESS", "FAILED", "PENDING", "REFUNDED"]},
        description="Only the four modeled transaction states are allowed in the warehouse.",
    ),
    QualityRule(
        rule_id="FIN-ENM-008",
        rule_name="Transaction currency is a valid enum",
        table_name="ods_transactions",
        column_name="currency",
        rule_type=RuleType.enum,
        severity=Severity.medium,
        threshold={"allowed_values": ["CNY", "USD", "EUR", "HKD"]},
        description="Currency must map to a configured settlement currency.",
    ),
    QualityRule(
        rule_id="FIN-FK-009",
        rule_name="Transaction user exists in ODS users",
        table_name="ods_transactions",
        column_name="user_id",
        rule_type=RuleType.foreign_key,
        severity=Severity.high,
        threshold={"parent_table": "ods_users", "parent_key": "user_id"},
        description="Every transaction user_id must resolve in the user dimension.",
    ),
    QualityRule(
        rule_id="FIN-FK-010",
        rule_name="Transaction account exists and belongs to the user",
        table_name="ods_transactions",
        column_name="account_id",
        rule_type=RuleType.foreign_key,
        severity=Severity.high,
        threshold={"parent_table": "ods_accounts", "owner_key": "user_id"},
        description="The account must exist and its owner must match the transaction user.",
    ),
    QualityRule(
        rule_id="FIN-FRE-011",
        rule_name="Transaction data is fresh within 24 hours",
        table_name="ods_transactions",
        column_name="transaction_time",
        rule_type=RuleType.freshness,
        severity=Severity.high,
        threshold={"max_age_hours": 24},
        description="The newest transaction must be no more than 24 hours older than the run as_of time.",
    ),
    QualityRule(
        rule_id="FIN-VOL-012",
        rule_name="Latest daily transaction volume is stable",
        table_name="ods_transactions",
        column_name="transaction_time",
        rule_type=RuleType.volume,
        severity=Severity.medium,
        threshold={"min_ratio": 0.7, "window_days": 7},
        description="The latest day must retain at least 70% of the trailing 7-day average volume.",
    ),
    QualityRule(
        rule_id="FIN-SCD-013",
        rule_name="SCD2 user has exactly one current version",
        table_name="dwd_users",
        column_name="is_current",
        rule_type=RuleType.scd2,
        severity=Severity.high,
        threshold={"current_count": 1},
        description="Each user must have exactly one row with is_current = 1.",
    ),
    QualityRule(
        rule_id="FIN-SCD-014",
        rule_name="SCD2 user effective range is valid",
        table_name="dwd_users",
        column_name="valid_from",
        rule_type=RuleType.scd2,
        severity=Severity.high,
        threshold={"sentinel": "9999-12-31"},
        description="valid_from must not be later than valid_to for historical versions.",
    ),
    QualityRule(
        rule_id="FIN-SCD-015",
        rule_name="SCD2 user versions do not overlap",
        table_name="dwd_users",
        column_name="valid_from",
        rule_type=RuleType.scd2,
        severity=Severity.critical,
        threshold={"max_overlap_count": 0},
        description="A user's effective versions must form a non-overlapping timeline.",
    ),
    QualityRule(
        rule_id="FIN-ACC-016",
        rule_name="Account status and balance are valid",
        table_name="ods_accounts",
        column_name="status",
        rule_type=RuleType.enum,
        severity=Severity.medium,
        threshold={"allowed_status": ["ACTIVE", "FROZEN", "CLOSED"], "min_balance": 0},
        description="Accounts must use a modeled status and carry a non-negative balance.",
    ),
    QualityRule(
        rule_id="FIN-XCHK-101",
        rule_name="ODS and DWD transaction counts match by day",
        table_name="dwd_transactions",
        column_name="transaction_id",
        rule_type=RuleType.cross_table,
        severity=Severity.high,
        threshold={
            "source_table": "ods_transactions",
            "target_table": "dwd_transactions",
            "count_tolerance": 0,
        },
        description="Daily transaction counts must not change silently between ODS and DWD.",
    ),
    QualityRule(
        rule_id="FIN-XCHK-102",
        rule_name="ODS and DWD transaction amounts match by day",
        table_name="dwd_transactions",
        column_name="amount",
        rule_type=RuleType.cross_table,
        severity=Severity.high,
        threshold={
            "source_table": "ods_transactions",
            "target_table": "dwd_transactions",
            "amount_tolerance": 0.01,
        },
        description="Daily transaction amount totals must reconcile between ODS and DWD.",
    ),
    QualityRule(
        rule_id="FIN-XCHK-103",
        rule_name="DWD and DWS daily amounts match",
        table_name="dws_daily_transaction_summary",
        column_name="total_amount",
        rule_type=RuleType.cross_table,
        severity=Severity.high,
        threshold={
            "source_table": "dwd_transactions",
            "target_table": "dws_daily_transaction_summary",
            "amount_tolerance": 0.01,
        },
        description="The DWS daily amount must equal the DWD transaction total for the same date and currency.",
    ),
    QualityRule(
        rule_id="FIN-XCHK-104",
        rule_name="DWD and DWS daily transaction counts match",
        table_name="dws_daily_transaction_summary",
        column_name="transaction_count",
        rule_type=RuleType.cross_table,
        severity=Severity.medium,
        threshold={
            "source_table": "dwd_transactions",
            "target_table": "dws_daily_transaction_summary",
            "count_tolerance": 0,
        },
        description="The DWS daily count must equal the DWD transaction count for the same date and currency.",
    ),
    QualityRule(
        rule_id="FIN-XCHK-105",
        rule_name="DWD and ADS daily amounts match",
        table_name="ads_daily_transaction_summary",
        column_name="total_amount",
        rule_type=RuleType.cross_table,
        severity=Severity.high,
        threshold={
            "source_table": "dwd_transactions",
            "target_table": "ads_daily_transaction_summary",
            "amount_tolerance": 0.01,
        },
        description="The ADS daily amount must reconcile to the DWD transaction total for the same date and currency.",
    ),
    QualityRule(
        rule_id="FIN-XCHK-106",
        rule_name="DWD and ADS daily transaction counts match",
        table_name="ads_daily_transaction_summary",
        column_name="transaction_count",
        rule_type=RuleType.cross_table,
        severity=Severity.medium,
        threshold={
            "source_table": "dwd_transactions",
            "target_table": "ads_daily_transaction_summary",
            "count_tolerance": 0,
        },
        description="The ADS daily count must reconcile to the DWD transaction count for the same date and currency.",
    ),
    QualityRule(
        rule_id="FIN-XCHK-107",
        rule_name="DWD and ADS user aggregates match",
        table_name="ads_user_transaction_stats",
        column_name="total_amount",
        rule_type=RuleType.cross_table,
        severity=Severity.high,
        threshold={
            "source_table": "dwd_transactions",
            "target_table": "ads_user_transaction_stats",
            "amount_tolerance": 0.01,
            "count_tolerance": 0,
        },
        description="Per-user transaction counts and amounts must reconcile between DWD and ADS.",
    ),
    QualityRule(
        rule_id="FIN-XCHK-108",
        rule_name="DWS and ADS date partitions are complete",
        table_name="ads_daily_transaction_summary",
        column_name="report_date",
        rule_type=RuleType.cross_table,
        severity=Severity.medium,
        threshold={
            "source_table": "dws_daily_transaction_summary",
            "target_table": "ads_daily_transaction_summary",
            "missing_partition_tolerance": 0,
        },
        description="Every DWS daily partition must be published to the ADS layer.",
    ),
)


_RULE_INDEX = {rule.rule_id: rule for rule in DEFAULT_RULES}
_OVERRIDES: dict[str, bool] = {}
_LOCK = threading.Lock()


def _with_override(rule: QualityRule) -> QualityRule:
    enabled = _OVERRIDES.get(rule.rule_id, rule.enabled)
    return rule.model_copy(update={"enabled": enabled})


def all_rules() -> list[QualityRule]:
    with _LOCK:
        return [_with_override(rule) for rule in DEFAULT_RULES]


def get_rule(rule_id: str) -> QualityRule | None:
    rule = _RULE_INDEX.get(rule_id)
    if rule is None:
        return None
    with _LOCK:
        return _with_override(rule)


def filter_rules(
    *,
    table_name: str | None = None,
    rule_type: RuleType | str | None = None,
    enabled: bool | None = None,
) -> list[QualityRule]:
    rules = all_rules()
    if table_name:
        rules = [rule for rule in rules if rule.table_name == table_name]
    if rule_type is not None:
        expected = rule_type if isinstance(rule_type, RuleType) else RuleType(str(rule_type))
        rules = [rule for rule in rules if rule.rule_type == expected]
    if enabled is not None:
        rules = [rule for rule in rules if rule.enabled is enabled]
    return rules


def set_rule_enabled(rule_id: str, enabled: bool) -> QualityRule:
    if rule_id not in _RULE_INDEX:
        raise KeyError(rule_id)
    with _LOCK:
        _OVERRIDES[rule_id] = bool(enabled)
        return _with_override(_RULE_INDEX[rule_id])


def load_rule_overrides(states: dict[str, bool]) -> None:
    with _LOCK:
        _OVERRIDES.clear()
        for rule_id, enabled in states.items():
            if rule_id in _RULE_INDEX:
                _OVERRIDES[rule_id] = bool(enabled)


def reset_rule_overrides() -> None:
    with _LOCK:
        _OVERRIDES.clear()
