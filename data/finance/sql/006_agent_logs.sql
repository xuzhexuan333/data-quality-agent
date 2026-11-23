-- Phase 4: durable agent execution logs.

CREATE TABLE IF NOT EXISTS agent_execution_logs (
    agent_run_id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    status TEXT NOT NULL,
    llm_enabled INTEGER NOT NULL,
    fallback_status TEXT,
    model TEXT,
    quality_run_id TEXT,
    report_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_agent_logs_created ON agent_execution_logs(created_at);
CREATE INDEX IF NOT EXISTS idx_agent_logs_status ON agent_execution_logs(status);
CREATE INDEX IF NOT EXISTS idx_agent_logs_quality_run ON agent_execution_logs(quality_run_id);
