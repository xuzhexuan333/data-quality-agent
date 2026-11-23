-- Phase 3: durable quality metadata and quarantine records.

CREATE TABLE IF NOT EXISTS quality_rules (
    rule_id TEXT PRIMARY KEY,
    rule_name TEXT NOT NULL,
    table_name TEXT NOT NULL,
    column_name TEXT,
    rule_type TEXT NOT NULL,
    severity TEXT NOT NULL,
    threshold_json TEXT NOT NULL,
    description TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quality_runs (
    run_id TEXT PRIMARY KEY,
    as_of TEXT NOT NULL,
    scope_json TEXT NOT NULL,
    trigger TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    total_rules INTEGER NOT NULL,
    passed_rules INTEGER NOT NULL,
    failed_rules INTEGER NOT NULL,
    skipped_rules INTEGER NOT NULL,
    error_rules INTEGER NOT NULL,
    quality_score INTEGER NOT NULL,
    abnormal_record_count INTEGER NOT NULL,
    quarantine_record_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rule_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES quality_runs(run_id) ON DELETE CASCADE,
    rule_id TEXT NOT NULL,
    rule_name TEXT NOT NULL,
    table_name TEXT NOT NULL,
    column_name TEXT,
    rule_type TEXT NOT NULL,
    severity TEXT NOT NULL,
    status TEXT NOT NULL,
    checked_count INTEGER NOT NULL,
    failed_count INTEGER NOT NULL,
    failed_record_keys_json TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    error TEXT,
    position INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS quarantine_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES quality_runs(run_id) ON DELETE CASCADE,
    rule_id TEXT NOT NULL,
    rule_name TEXT NOT NULL,
    table_name TEXT NOT NULL,
    layer TEXT NOT NULL,
    record_key TEXT NOT NULL,
    record_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    severity TEXT NOT NULL,
    discovered_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN',
    UNIQUE(run_id, rule_id, record_key)
);

CREATE INDEX IF NOT EXISTS idx_quality_runs_started ON quality_runs(started_at);
CREATE INDEX IF NOT EXISTS idx_rule_results_run ON rule_results(run_id);
CREATE INDEX IF NOT EXISTS idx_rule_results_table ON rule_results(table_name);
CREATE INDEX IF NOT EXISTS idx_quarantine_table_time ON quarantine_records(table_name, discovered_at);
CREATE INDEX IF NOT EXISTS idx_quarantine_rule ON quarantine_records(rule_id);
CREATE INDEX IF NOT EXISTS idx_quarantine_status ON quarantine_records(status);
CREATE INDEX IF NOT EXISTS idx_quarantine_run ON quarantine_records(run_id);
