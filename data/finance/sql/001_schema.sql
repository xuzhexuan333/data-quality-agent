-- Financial Data Quality Agent - Phase 1 warehouse schema.
-- Business tables keep raw ODS rows (no business primary-key constraint) so
-- duplicate keys remain observable and can be quarantined by the rule engine.

CREATE TABLE IF NOT EXISTS ods_users (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    user_name TEXT,
    city TEXT,
    user_level TEXT,
    status TEXT,
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS ods_accounts (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id TEXT,
    user_id TEXT,
    account_type TEXT,
    currency TEXT,
    balance REAL,
    status TEXT,
    opened_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS ods_transactions (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id TEXT,
    user_id TEXT,
    account_id TEXT,
    amount REAL,
    currency TEXT,
    transaction_type TEXT,
    status TEXT,
    channel TEXT,
    transaction_time TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS dwd_users (
    user_id TEXT NOT NULL,
    user_name TEXT,
    city TEXT,
    user_level TEXT,
    status TEXT,
    valid_from TEXT NOT NULL,
    valid_to TEXT,
    is_current INTEGER NOT NULL DEFAULT 1,
    version INTEGER NOT NULL,
    updated_at TEXT,
    PRIMARY KEY (user_id, version)
);

CREATE TABLE IF NOT EXISTS dwd_accounts (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id TEXT,
    user_id TEXT,
    account_type TEXT,
    currency TEXT,
    balance REAL,
    status TEXT,
    opened_at TEXT,
    updated_at TEXT,
    load_date TEXT
);

CREATE TABLE IF NOT EXISTS dwd_transactions (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id TEXT,
    user_id TEXT,
    account_id TEXT,
    amount REAL,
    currency TEXT,
    transaction_type TEXT,
    status TEXT,
    channel TEXT,
    transaction_time TEXT,
    updated_at TEXT,
    load_date TEXT
);

CREATE INDEX IF NOT EXISTS idx_ods_transactions_txn ON ods_transactions(transaction_id);
CREATE INDEX IF NOT EXISTS idx_ods_transactions_user ON ods_transactions(user_id);
CREATE INDEX IF NOT EXISTS idx_ods_transactions_time ON ods_transactions(transaction_time);
CREATE INDEX IF NOT EXISTS idx_ods_accounts_user ON ods_accounts(user_id);
CREATE INDEX IF NOT EXISTS idx_dwd_users_current ON dwd_users(user_id, is_current);
CREATE INDEX IF NOT EXISTS idx_dwd_transactions_txn ON dwd_transactions(transaction_id);
CREATE INDEX IF NOT EXISTS idx_dwd_transactions_date ON dwd_transactions(load_date);
