-- Derive the DWD layer from the ODS snapshot.
-- The controlled defect for the ODS/DWD consistency phase is intentional:
-- DWD de-duplicates transaction_id while ODS keeps every raw duplicate row.

DELETE FROM dwd_accounts;
INSERT INTO dwd_accounts (
    account_id,
    user_id,
    account_type,
    currency,
    balance,
    status,
    opened_at,
    updated_at,
    load_date
)
SELECT
    account_id,
    user_id,
    account_type,
    currency,
    balance,
    status,
    opened_at,
    updated_at,
    '2026-08-08'
FROM ods_accounts;

DELETE FROM dwd_transactions;
INSERT INTO dwd_transactions (
    transaction_id,
    user_id,
    account_id,
    amount,
    currency,
    transaction_type,
    status,
    channel,
    transaction_time,
    updated_at,
    load_date
)
SELECT
    transaction_id,
    user_id,
    account_id,
    amount,
    currency,
    transaction_type,
    status,
    channel,
    transaction_time,
    updated_at,
    '2026-08-08'
FROM (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY transaction_id
            ORDER BY updated_at DESC, row_id DESC
        ) AS row_rank
    FROM ods_transactions
)
WHERE row_rank = 1;
