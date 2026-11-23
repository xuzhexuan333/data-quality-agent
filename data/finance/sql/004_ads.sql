-- ADS layer: application-facing summaries.
-- Two controlled defects are intentionally injected for Phase 2 consistency
-- detection and are documented in data/finance/FAULTS.md:
--   1. the 2026-08-05 partition is missing;
--   2. one daily row (2026-08-06 / CNY) and one user row (U0001) use the
--      SUCCESS-only business filter, so their values differ from DWD/DWS.

CREATE TABLE IF NOT EXISTS ads_daily_transaction_summary (
    report_date TEXT NOT NULL,
    currency TEXT NOT NULL,
    transaction_count INTEGER NOT NULL,
    total_amount REAL NOT NULL,
    avg_amount REAL,
    success_rate REAL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (report_date, currency)
);

CREATE TABLE IF NOT EXISTS ads_user_transaction_stats (
    user_id TEXT PRIMARY KEY,
    transaction_count INTEGER NOT NULL,
    total_amount REAL NOT NULL,
    user_rank INTEGER,
    updated_at TEXT NOT NULL
);

DELETE FROM ads_daily_transaction_summary;
INSERT INTO ads_daily_transaction_summary (
    report_date,
    currency,
    transaction_count,
    total_amount,
    avg_amount,
    success_rate,
    updated_at
)
WITH published AS (
    SELECT
        summary_date,
        currency,
        CASE
            WHEN summary_date = '2026-08-06' AND currency = 'CNY' THEN success_count
            ELSE transaction_count
        END AS published_count,
        CASE
            WHEN summary_date = '2026-08-06' AND currency = 'CNY' THEN success_amount
            ELSE total_amount
        END AS published_amount,
        success_count,
        transaction_count
    FROM dws_daily_transaction_summary
    WHERE summary_date <> '2026-08-05'
)
SELECT
    summary_date AS report_date,
    currency,
    published_count AS transaction_count,
    published_amount AS total_amount,
    ROUND(published_amount * 1.0 / NULLIF(published_count, 0), 2) AS avg_amount,
    ROUND(success_count * 1.0 / NULLIF(transaction_count, 0), 4) AS success_rate,
    '2026-08-08T12:00:00Z' AS updated_at
FROM published;

DELETE FROM ads_user_transaction_stats;
INSERT INTO ads_user_transaction_stats (
    user_id,
    transaction_count,
    total_amount,
    user_rank,
    updated_at
)
WITH published AS (
    SELECT
        user_id,
        CASE WHEN user_id = 'U0001' THEN success_count ELSE transaction_count END AS published_count,
        CASE WHEN user_id = 'U0001' THEN success_amount ELSE total_amount END AS published_amount
    FROM dws_user_transaction_stats
    WHERE user_id <> 'U0002'
)
SELECT
    user_id,
    published_count AS transaction_count,
    published_amount AS total_amount,
    RANK() OVER (ORDER BY published_amount DESC) AS user_rank,
    '2026-08-08T12:00:00Z' AS updated_at
FROM published;
