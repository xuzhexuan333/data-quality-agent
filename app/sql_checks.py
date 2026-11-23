"""SQL implementations for the relational financial quality rules.

Every statement returns ``record_key`` rows for row-level findings, or one
aggregate row with a ``failed`` flag for table-level findings. All identifiers
are fixed in the catalog; only threshold values and as_of are parameterized.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class SQLCheck:
    rule_id: str
    mode: Literal["rows", "aggregate"]
    sql: str


SQL_CHECKS: dict[str, SQLCheck] = {
    "FIN-TYP-002": SQLCheck(
        rule_id="FIN-TYP-002",
        mode="rows",
        sql="""
            SELECT
                COALESCE(t.transaction_id, 'row:' || t.row_id) AS record_key,
                t.transaction_id,
                typeof(t.amount) AS amount_type,
                t.amount AS amount_value,
                t.transaction_time
            FROM ods_transactions t
            WHERE (
                    t.amount IS NOT NULL
                    AND typeof(t.amount) NOT IN ('real', 'integer')
                )
               OR (
                    t.transaction_time IS NOT NULL
                    AND datetime(t.transaction_time) IS NULL
                )
            ORDER BY t.row_id
        """,
    ),
    "FIN-PK-003": SQLCheck(
        rule_id="FIN-PK-003",
        mode="rows",
        sql="""
            SELECT
                COALESCE(t.transaction_id, 'row:' || t.row_id) AS record_key,
                t.transaction_id,
                t.updated_at
            FROM ods_transactions t
            JOIN (
                SELECT transaction_id
                FROM ods_transactions
                WHERE transaction_id IS NOT NULL
                GROUP BY transaction_id
                HAVING COUNT(*) > 1
            ) duplicates
              ON t.transaction_id = duplicates.transaction_id
            ORDER BY t.transaction_id, t.row_id
        """,
    ),
    "FIN-NN-004": SQLCheck(
        rule_id="FIN-NN-004",
        mode="rows",
        sql="""
            SELECT
                COALESCE(transaction_id, 'row:' || row_id) AS record_key,
                transaction_id,
                TRIM(
                    CASE WHEN transaction_id IS NULL THEN 'transaction_id,' ELSE '' END ||
                    CASE WHEN user_id IS NULL THEN 'user_id,' ELSE '' END ||
                    CASE WHEN account_id IS NULL THEN 'account_id,' ELSE '' END ||
                    CASE WHEN amount IS NULL THEN 'amount,' ELSE '' END ||
                    CASE WHEN status IS NULL THEN 'status,' ELSE '' END,
                    ','
                ) AS missing_columns
            FROM ods_transactions
            WHERE transaction_id IS NULL
               OR user_id IS NULL
               OR account_id IS NULL
               OR amount IS NULL
               OR status IS NULL
            ORDER BY row_id
        """,
    ),
    "FIN-RNG-005": SQLCheck(
        rule_id="FIN-RNG-005",
        mode="rows",
        sql="""
            SELECT
                COALESCE(transaction_id, 'row:' || row_id) AS record_key,
                transaction_id,
                amount
            FROM ods_transactions
            WHERE amount IS NOT NULL
              AND typeof(amount) IN ('real', 'integer')
              AND amount < 0
            ORDER BY row_id
        """,
    ),
    "FIN-RNG-006": SQLCheck(
        rule_id="FIN-RNG-006",
        mode="rows",
        sql="""
            SELECT
                COALESCE(transaction_id, 'row:' || row_id) AS record_key,
                transaction_id,
                amount
            FROM ods_transactions
            WHERE amount IS NOT NULL
              AND typeof(amount) IN ('real', 'integer')
              AND amount > :max_amount
            ORDER BY row_id
        """,
    ),
    "FIN-ENM-007": SQLCheck(
        rule_id="FIN-ENM-007",
        mode="rows",
        sql="""
            SELECT
                COALESCE(transaction_id, 'row:' || row_id) AS record_key,
                transaction_id,
                status
            FROM ods_transactions
            WHERE status IS NOT NULL
              AND status NOT IN ('SUCCESS', 'FAILED', 'PENDING', 'REFUNDED')
            ORDER BY row_id
        """,
    ),
    "FIN-ENM-008": SQLCheck(
        rule_id="FIN-ENM-008",
        mode="rows",
        sql="""
            SELECT
                COALESCE(transaction_id, 'row:' || row_id) AS record_key,
                transaction_id,
                currency
            FROM ods_transactions
            WHERE currency IS NOT NULL
              AND currency NOT IN ('CNY', 'USD', 'EUR', 'HKD')
            ORDER BY row_id
        """,
    ),
    "FIN-FK-009": SQLCheck(
        rule_id="FIN-FK-009",
        mode="rows",
        sql="""
            SELECT
                COALESCE(t.transaction_id, 'row:' || t.row_id) AS record_key,
                t.transaction_id,
                t.user_id
            FROM ods_transactions t
            LEFT JOIN ods_users u ON t.user_id = u.user_id
            WHERE t.user_id IS NOT NULL
              AND u.user_id IS NULL
            ORDER BY t.row_id
        """,
    ),
    "FIN-FK-010": SQLCheck(
        rule_id="FIN-FK-010",
        mode="rows",
        sql="""
            SELECT
                COALESCE(t.transaction_id, 'row:' || t.row_id) AS record_key,
                t.transaction_id,
                t.user_id,
                t.account_id,
                a.user_id AS account_owner
            FROM ods_transactions t
            LEFT JOIN ods_accounts a ON t.account_id = a.account_id
            WHERE t.account_id IS NOT NULL
              AND (
                    a.account_id IS NULL
                    OR (
                        t.user_id IS NOT NULL
                        AND a.user_id <> t.user_id
                    )
              )
            ORDER BY t.row_id
        """,
    ),
    "FIN-FRE-011": SQLCheck(
        rule_id="FIN-FRE-011",
        mode="aggregate",
        sql="""
            SELECT
                CASE
                    WHEN MAX(transaction_time) IS NULL THEN 1
                    WHEN (
                        julianday(:as_of) - julianday(MAX(transaction_time))
                    ) * 24 > :max_age_hours THEN 1
                    ELSE 0
                END AS failed,
                MAX(transaction_time) AS latest_transaction_time,
                ROUND(
                    (julianday(:as_of) - julianday(MAX(transaction_time))) * 24,
                    2
                ) AS age_hours,
                :max_age_hours AS max_age_hours,
                :as_of AS as_of
            FROM ods_transactions
        """,
    ),
    "FIN-VOL-012": SQLCheck(
        rule_id="FIN-VOL-012",
        mode="aggregate",
        sql="""
            WITH daily AS (
                SELECT
                    date(transaction_time) AS transaction_date,
                    COUNT(*) AS transaction_count
                FROM ods_transactions
                WHERE transaction_time IS NOT NULL
                GROUP BY date(transaction_time)
            ),
            ranked AS (
                SELECT
                    transaction_date,
                    transaction_count,
                    ROW_NUMBER() OVER (
                        ORDER BY transaction_date DESC
                    ) AS day_rank
                FROM daily
            ),
            aggregate AS (
                SELECT
                    MAX(CASE WHEN day_rank = 1 THEN transaction_date END) AS latest_date,
                    MAX(CASE WHEN day_rank = 1 THEN transaction_count END) AS latest_count,
                    AVG(CASE WHEN day_rank BETWEEN 2 AND 8 THEN transaction_count END) AS prior_avg,
                    COUNT(CASE WHEN day_rank BETWEEN 2 AND 8 THEN 1 END) AS baseline_days
                FROM ranked
            )
            SELECT
                CASE
                    WHEN latest_count IS NULL THEN 1
                    WHEN prior_avg IS NULL OR prior_avg = 0 THEN 1
                    WHEN latest_count < prior_avg * :min_ratio THEN 1
                    ELSE 0
                END AS failed,
                latest_date,
                latest_count,
                ROUND(prior_avg, 2) AS prior_avg,
                baseline_days,
                CASE
                    WHEN prior_avg IS NULL OR prior_avg = 0 THEN NULL
                    ELSE ROUND(latest_count * 1.0 / prior_avg, 3)
                END AS ratio,
                :min_ratio AS min_ratio
            FROM aggregate
        """,
    ),
    "FIN-SCD-013": SQLCheck(
        rule_id="FIN-SCD-013",
        mode="rows",
        sql="""
            SELECT
                user_id AS record_key,
                user_id,
                COUNT(*) AS version_count,
                SUM(CASE WHEN is_current = 1 THEN 1 ELSE 0 END) AS current_count
            FROM dwd_users
            GROUP BY user_id
            HAVING SUM(CASE WHEN is_current = 1 THEN 1 ELSE 0 END) <> 1
            ORDER BY user_id
        """,
    ),
    "FIN-SCD-014": SQLCheck(
        rule_id="FIN-SCD-014",
        mode="rows",
        sql="""
            SELECT
                user_id || ':' || version AS record_key,
                user_id,
                version,
                valid_from,
                valid_to
            FROM dwd_users
            WHERE valid_to IS NOT NULL
              AND valid_to <> ''
              AND valid_to <> '9999-12-31'
              AND valid_from > valid_to
            ORDER BY user_id, version
        """,
    ),
    "FIN-SCD-015": SQLCheck(
        rule_id="FIN-SCD-015",
        mode="rows",
        sql="""
            SELECT
                a.user_id || ':' || a.version AS record_key,
                a.user_id,
                a.version AS version,
                b.version AS overlapping_version,
                a.valid_from,
                a.valid_to,
                b.valid_from AS overlapping_valid_from,
                b.valid_to AS overlapping_valid_to
            FROM dwd_users a
            JOIN dwd_users b
              ON a.user_id = b.user_id
             AND a.version < b.version
             AND a.valid_from < COALESCE(NULLIF(b.valid_to, ''), '9999-12-31')
             AND b.valid_from < COALESCE(NULLIF(a.valid_to, ''), '9999-12-31')
            ORDER BY a.user_id, a.version
        """,
    ),
    "FIN-ACC-016": SQLCheck(
        rule_id="FIN-ACC-016",
        mode="rows",
        sql="""
            SELECT
                COALESCE(account_id, 'row:' || row_id) AS record_key,
                account_id,
                status,
                balance
            FROM ods_accounts
            WHERE (
                    status IS NOT NULL
                    AND status NOT IN ('ACTIVE', 'FROZEN', 'CLOSED')
                )
               OR (
                    balance IS NOT NULL
                    AND balance < 0
                )
            ORDER BY row_id
        """,
    ),
}


def get_sql_check(rule_id: str) -> SQLCheck | None:
    return SQL_CHECKS.get(rule_id)
