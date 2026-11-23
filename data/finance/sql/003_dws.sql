-- DWS layer: daily transaction summary and user-level stats.
-- These tables aggregate the DWD transaction detail without applying the
-- downstream ADS business filters.

CREATE TABLE IF NOT EXISTS dws_daily_transaction_summary (
    summary_date TEXT NOT NULL,
    currency TEXT NOT NULL,
    transaction_count INTEGER NOT NULL,
    success_count INTEGER NOT NULL,
    failed_count INTEGER NOT NULL,
    refund_count INTEGER NOT NULL,
    pending_count INTEGER NOT NULL,
    total_amount REAL NOT NULL,
    success_amount REAL NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (summary_date, currency)
);

CREATE TABLE IF NOT EXISTS dws_user_transaction_stats (
    user_id TEXT PRIMARY KEY,
    transaction_count INTEGER NOT NULL,
    success_count INTEGER NOT NULL,
    total_amount REAL NOT NULL,
    success_amount REAL NOT NULL,
    last_transaction_at TEXT,
    updated_at TEXT NOT NULL
);

DELETE FROM dws_daily_transaction_summary;
INSERT INTO dws_daily_transaction_summary (
    summary_date,
    currency,
    transaction_count,
    success_count,
    failed_count,
    refund_count,
    pending_count,
    total_amount,
    success_amount,
    updated_at
)
SELECT
    date(transaction_time) AS summary_date,
    currency,
    COUNT(*) AS transaction_count,
    SUM(CASE WHEN status = 'SUCCESS' THEN 1 ELSE 0 END) AS success_count,
    SUM(CASE WHEN status = 'FAILED' THEN 1 ELSE 0 END) AS failed_count,
    SUM(CASE WHEN status = 'REFUNDED' THEN 1 ELSE 0 END) AS refund_count,
    SUM(CASE WHEN status = 'PENDING' THEN 1 ELSE 0 END) AS pending_count,
    ROUND(SUM(CAST(amount AS REAL)), 2) AS total_amount,
    ROUND(SUM(CASE WHEN status = 'SUCCESS' THEN CAST(amount AS REAL) ELSE 0 END), 2) AS success_amount,
    '2026-08-08T12:00:00Z' AS updated_at
FROM dwd_transactions
WHERE transaction_time IS NOT NULL
GROUP BY date(transaction_time), currency;

DELETE FROM dws_user_transaction_stats;
INSERT INTO dws_user_transaction_stats (
    user_id,
    transaction_count,
    success_count,
    total_amount,
    success_amount,
    last_transaction_at,
    updated_at
)
SELECT
    user_id,
    COUNT(*) AS transaction_count,
    SUM(CASE WHEN status = 'SUCCESS' THEN 1 ELSE 0 END) AS success_count,
    ROUND(SUM(CAST(amount AS REAL)), 2) AS total_amount,
    ROUND(SUM(CASE WHEN status = 'SUCCESS' THEN CAST(amount AS REAL) ELSE 0 END), 2) AS success_amount,
    MAX(transaction_time) AS last_transaction_at,
    '2026-08-08T12:00:00Z' AS updated_at
FROM dwd_transactions
WHERE user_id IS NOT NULL
GROUP BY user_id;
