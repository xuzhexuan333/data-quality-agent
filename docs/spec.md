# Specification

Data Quality Agent is a data reliability agent for local experimentation with dataset validation workflows. The core checks are deterministic, and an optional OpenAI-compatible tool-calling agent can inspect datasets with explicit tools before returning a structured answer.

## Purpose

The system turns dataset records and metadata into a structured quality report. It is designed for inspection rather than automation theater: checks are explicit, findings are typed, and scoring can be tested.

## Non-Goals

- No production warehouse connection in the default path.
- No upload of private data.
- No required LLM provider.
- No required external storage.
- No hidden network calls in the default path.

## Functional Requirements

- List available datasets.
- Return dataset metadata by id.
- Generate a column-level profile for a known dataset.
- Generate a quality report for a known dataset.
- Include score, status, findings, likely causes, recommendations, timestamp, and trace.
- Include an `llm_assessment` object that is disabled by default and populated when an OpenAI-compatible provider is configured.
- Generate an optional `agent-report` where the LLM chooses data-quality tools and attaches the deterministic source-of-truth report.
- Accept bounded CSV exports from business workflows with provided owner, primary key, expected columns, and description.
- Support a seeded read-only PostgreSQL support-ticket report and agent-report route for local business-table demos.
- Return a clear 404 for unknown datasets.
- Render a browser dashboard with the same backend data.

## Runtime Contracts

### DatasetSummary

A dataset summary describes ownership, primary key, expected columns, freshness metadata, and purpose.

### DatasetProfile

A dataset profile summarizes row count, column count, dtypes, missingness, uniqueness, and samples.

### QualityFinding

A finding is one failed or suspicious check. It includes severity, evidence, and a recommended remediation.

### QualityReport

The report is the final output. It should be useful both as JSON and as a source for future markdown/text exports.

### LLMAssessment

The optional LLM assessment includes model/provider metadata, summary, risk level, evidence used, suggested actions, estimated cost, evaluation metadata, and error state. It must remain structured and testable.

### AgentRunReport

The optional agent report includes model-selected tool calls, result previews, final answer, deterministic report attachment, evaluation metadata, and disabled/error states.

## Check Contracts

Current checks are deterministic local functions:

- required columns
- schema drift
- missing values
- duplicate primary keys
- freshness SLA
- numeric outliers
- negative business values
- volume baseline

Future checks should follow the same pattern:

- explicit inputs
- typed findings
- deterministic evidence
- no hidden mutation
- tested edge cases

## Business Data Contracts

CSV uploads must:

- use a `.csv` filename
- stay below the configured upload-size, row-count, and column-count limits
- include the declared primary-key column
- provide dataset owner and dataset name context through form fields

Uploaded files are parsed for the current request and are not persisted by the app.

## Commands

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
uvicorn app.main:app --reload
python -m pytest
```

Docker:

```bash
docker build -t data-quality-agent .
docker run --rm -p 8000:8000 data-quality-agent
docker compose up --build
```

PostgreSQL demo:

```bash
curl -X POST http://127.0.0.1:8000/postgres/support-tickets/quality-report
curl -X POST http://127.0.0.1:8000/postgres/support-tickets/agent-report
curl -X POST http://127.0.0.1:8000/datasets/orders_daily/incident-report.md
```

## Finance Warehouse (Phase 1 + Phase 2)

The finance track adds a SQLite-backed warehouse and a deterministic quality engine:

- ODS: `ods_users`, `ods_accounts`, `ods_transactions`
- DWD: `dwd_users` (SCD2), `dwd_accounts`, `dwd_transactions`
- DWS: `dws_daily_transaction_summary`, `dws_user_transaction_stats`
- ADS: `ads_daily_transaction_summary`, `ads_user_transaction_stats`

Rules are defined in `app/quality_rules.py` with `rule_id`, `rule_name`, `table_name`,
`column_name`, `rule_type`, `severity`, `threshold`, `description`, and `enabled`.
SQL rules run through `app/sql_checks.py`. Eight cross-layer rules run through
`app/consistency_checker.py` and cover ODS/DWD counts and amounts, DWD/DWS and
DWD/ADS daily metrics, user aggregates, and partition coverage.

`app/data_lineage.py` exposes the warehouse DAG and downstream impact analysis.
`app/quality_store.py` persists rule state, quality runs, and per-rule results;
`app/quarantine.py` retains failed record payloads, supports filtered queries and
status updates, and exports CSV. Table-level aggregate failures remain in
`rule_results` because they do not map to a single source record.

Run history and quarantine records survive process restarts in SQLite. The default
database is `.data/financial_quality.sqlite`, configurable through
`FINANCE_DB_PATH`.

The finance agent exposes eight read-only tools:

- `get_table_schema`
- `profile_dataset`
- `run_quality_checks`
- `compare_table_counts`
- `detect_data_drift`
- `analyze_failed_records`
- `generate_quality_report`
- `suggest_data_fix`

Without `OPENAI_API_KEY`, the agent runs a deterministic tool sequence and returns
`status=DEGRADED` with a complete report. With a key, the LLM selects tools and
explains evidence; Python remains the only source of computed metrics. Agent reports
must cite real `rule_id`/`run_id` values and suggestions are always read-only.
Execution reports are persisted in `agent_execution_logs`.

The finance dashboard is served at `/finance/dashboard` with additional pages for
quality, quarantine, consistency, and agent interactions. `GET
/finance/dashboard/summary` provides aggregated dashboard data. The UI uses plain
HTML/CSS/JavaScript and inline SVG; it has no external CDN or build step.

## Quality Bar

- Tests must pass locally and in CI.
- New datasets should be deterministic.
- New report fields should be represented as typed Pydantic models.
- Incident exports should preserve the evidence trail and avoid raw sensitive data.
- New integrations should not require secrets in the default path.
- Database integrations should use read-only users and reproducible local fixtures when possible.
- Documentation should describe behavior without overstating production readiness.
- LLM features must preserve deterministic fallback behavior and avoid sending sensitive fields.
- Tool-calling features must expose small explicit tools rather than unrestricted code execution.
- Business-data uploads must be bounded, read-only, and validated before analysis.
