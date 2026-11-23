# Financial Data Quality Agent

A local-first financial data quality platform built with **Python, FastAPI, Pandas,
Pydantic, SQLite, and Pytest**.

The project simulates a financial warehouse across **ODS → DWD → DWS → ADS** layers,
runs deterministic quality rules with SQL and Pandas, isolates failed records, and
uses an optional OpenAI-compatible agent to explain evidence and suggest read-only
remediation.

The legacy general-purpose data-quality pipeline remains available at `/datasets`
and `/business-data`. The finance warehouse is exposed under `/finance`.

## Highlights

- **SQL-first rule engine**: 24 typed rules across schema, null, uniqueness, range,
  enum, foreign-key, freshness, volume, SCD Type 2, and cross-layer consistency checks
- **Cross-layer reconciliation**: ODS ↔ DWD ↔ DWS ↔ ADS counts, amounts, user
  aggregates, and date partitions
- **Data lineage**: table-level graph with upstream/downstream impact analysis
- **Durable quality metadata**: SQLite persistence for rules, runs, rule results,
  and quarantine records
- **Quarantine workflow**: failed records retained with rule evidence, filterable
  queries, status updates, and CSV export
- **Finance tool-calling agent**: 8 read-only tools, deterministic fallback when no
  LLM key is configured, cited rule/run evidence, and durable execution logs
- **Industrial dashboard**: overview, quality-run detail, quarantine workflow,
  consistency comparison, and agent console with no frontend build step
- **Pandas profiling**: missingness, unique counts, value distributions, numeric
  statistics, and invalid-value counts
- **Financial warehouse**: ODS/DWD/DWS/ADS tables in SQLite, built from deterministic
  seed CSVs
- **Deterministic scoring**: severity-weighted rule pass rate with reproducible results
- **Optional LLM agent**: tool calling for legacy datasets; uses no paid API by default
- **Read-only by design**: quality checks, profiling, and API reads use SQLite read-only
  connections; no endpoint modifies production business data
- **FastAPI + Pydantic**: typed API contracts and OpenAPI docs
- **Docker + GitHub Actions**: container build and core test suite

## Architecture

```text
Data sources
  ├─ built-in demo datasets        app/data.py
  ├─ bounded CSV upload           app/business_data.py
  ├─ read-only PostgreSQL         app/postgres_adapter.py
  └─ finance seed CSV             data/finance/ods|dwd/*.csv
          │
          ▼
Quality layer
  ├─ legacy: profiler.py / checks.py / agent.py / verifier.py
  └─ finance: quality_rules.py / sql_checks.py /
              financial_checks.py / financial_profiler.py /
              consistency_checker.py / data_lineage.py
          │
          ▼
Contracts and persistence
  ├─ QualityReport / AgentRunReport
  ├─ RunTraceStore (memory + optional SQLite)
  └─ Finance QualityRunResult + SQLite quality metadata/quarantine
          │
          ▼
Outputs
  ├─ FastAPI: /datasets, /business-data, /postgres, /finance
  ├─ Finance consistency, lineage, and quarantine endpoints
  ├─ Markdown incident export
  └─ Browser dashboard at /dashboard
```

See [architecture.md](docs/architecture.md) and [spec.md](docs/spec.md) for details.
Deployment instructions are in [deployment.md](docs/deployment.md); concrete curl
examples are in [api-examples.md](docs/api-examples.md).

## Quick Start

Using Conda:

```powershell
conda activate data-quality-agent
cd E:\workspace\data-quality-agent

python -m pytest
uvicorn app.main:app --reload
```

Then open:

- API docs: `http://127.0.0.1:8000/docs`
- Legacy dashboard: `http://127.0.0.1:8000/dashboard`
- Finance catalog: `http://127.0.0.1:8000/finance/catalog`

### Finance warehouse

The finance database defaults to `.data/financial_quality.sqlite` and is seeded
automatically on first `/finance/*` request. It contains ODS, DWD, DWS, and ADS
tables. To rebuild it explicitly:

```bash
python scripts/build_finance_seed.py
python scripts/build_finance_warehouse.py
```

Override the database path with `FINANCE_DB_PATH`.

Trigger a quality run:

```bash
curl -X POST http://127.0.0.1:8000/finance/quality-runs \
  -H "Content-Type: application/json" \
  -d '{"trigger":"manual"}'
```

The committed seed intentionally contains controlled defects documented in
[data/finance/FAULTS.md](data/finance/FAULTS.md), so the default run produces real
findings instead of a clean demo.

## API

### Legacy quality API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Health check |
| GET | `/datasets` | List built-in datasets |
| GET | `/datasets/{id}` | Dataset metadata |
| GET | `/datasets/{id}/profile` | Column profile |
| POST | `/datasets/{id}/quality-report` | Deterministic quality report |
| POST | `/datasets/{id}/incident-report.md` | Markdown incident report |
| POST | `/datasets/{id}/agent-report` | Optional LLM tool-calling report |
| GET | `/datasets/{id}/memory` | Recent trace memory |
| POST | `/business-data/quality-report` | Analyse an uploaded CSV |
| POST | `/business-data/agent-report` | Agent report for an uploaded CSV |
| POST | `/postgres/support-tickets/quality-report` | Read-only PostgreSQL demo |
| GET | `/runs/{trace_id}` | Sanitized run trace |
| GET | `/dashboard` | Browser dashboard |

### Finance API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/finance/catalog` | Warehouse table catalog |
| GET | `/finance/tables/{table}/schema` | Table schema |
| GET | `/finance/tables/{table}/profile` | Pandas profile |
| GET | `/finance/rules` | Rule catalog |
| PATCH | `/finance/rules/{rule_id}` | Enable/disable a rule |
| POST | `/finance/quality-runs` | Trigger a quality run |
| GET | `/finance/quality-runs` | List runs |
| GET | `/finance/quality-runs/{run_id}` | Run details and rule results |
| GET | `/finance/consistency` | Cross-layer consistency report |
| GET | `/finance/lineage` | Table-level lineage graph |
| GET | `/finance/lineage/impact` | Downstream impact for a table |
| GET | `/finance/quarantine` | Query quarantined records |
| GET | `/finance/quarantine/export.csv` | Export filtered quarantine rows |
| PATCH | `/finance/quarantine/{id}` | Mark record acknowledged/ignored |
| POST | `/finance/agent/query` | Run the finance quality agent |
| GET | `/finance/agent/runs` | List persisted agent executions |
| GET | `/finance/agent/runs/{agent_run_id}` | Agent report detail |
| GET | `/finance/dashboard` | Finance overview page |
| GET | `/finance/dashboard/summary` | Dashboard KPI/trend JSON |
| GET | `/finance/dashboard/quality` | Quality-run page |
| GET | `/finance/dashboard/quarantine` | Quarantine page |
| GET | `/finance/dashboard/consistency` | Consistency page |
| GET | `/finance/dashboard/agent` | Agent page |

## Quality Rules

### Legacy checks

Schema drift, missing values, duplicate primary keys, freshness SLA, numeric
outliers, negative values, and volume anomalies.

### Finance rules (Phase 1 + Phase 2)

| Area | Rule IDs |
| --- | --- |
| Schema / type | `FIN-SCH-001`, `FIN-TYP-002` |
| Identity / nulls | `FIN-PK-003`, `FIN-NN-004` |
| Amount / enum | `FIN-RNG-005`, `FIN-RNG-006`, `FIN-ENM-007`, `FIN-ENM-008` |
| Relationships | `FIN-FK-009`, `FIN-FK-010` |
| Freshness / volume | `FIN-FRE-011`, `FIN-VOL-012` |
| SCD Type 2 | `FIN-SCD-013`, `FIN-SCD-014`, `FIN-SCD-015` |
| Account domain | `FIN-ACC-016` |
| Cross-layer | `FIN-XCHK-101` ~ `FIN-XCHK-108` |

Every rule carries `rule_id`, `rule_name`, `table_name`, `column_name`, `rule_type`,
`severity`, `threshold`, `description`, and `enabled`. Results include failed record
keys and evidence.

Scoring:

```text
CRITICAL=4, HIGH=3, MEDIUM=2, LOW=1
quality_score = round(100 × passed rule weight / participating rule weight)
```

## Cross-Layer Consistency

`GET /finance/consistency` runs eight checks over the available date range:

| Rule | Comparison |
| --- | --- |
| `FIN-XCHK-101` | ODS vs DWD transaction count by date/currency |
| `FIN-XCHK-102` | ODS vs DWD transaction amount by date/currency |
| `FIN-XCHK-103` | DWD vs DWS daily amount |
| `FIN-XCHK-104` | DWD vs DWS daily count |
| `FIN-XCHK-105` | DWD vs ADS daily amount |
| `FIN-XCHK-106` | DWD vs ADS daily count |
| `FIN-XCHK-107` | DWD vs ADS user aggregates |
| `FIN-XCHK-108` | DWS vs ADS date partition coverage |

The seeded warehouse intentionally includes:

- an ODS duplicate removed by the DWD de-duplication step
- a missing ADS partition for `2026-08-05`
- one ADS daily row and one ADS user row using a SUCCESS-only filter

The default seed therefore reports 2 passing and 6 failing consistency checks,
with failed keys such as `2026-07-30|USD`, `2026-08-05|CNY`, and `U0002`.
Every check returns numeric differences, reason candidates, and lineage paths.

```bash
curl http://127.0.0.1:8000/finance/consistency
curl "http://127.0.0.1:8000/finance/consistency?date_from=2026-08-01&date_to=2026-08-06"
curl http://127.0.0.1:8000/finance/lineage
curl "http://127.0.0.1:8000/finance/lineage/impact?table=ods_transactions"
```

## Persistence and Quarantine

Quality metadata is stored in the same SQLite database as the warehouse:

| Table | Purpose |
| --- | --- |
| `quality_rules` | Rule catalog and persisted enabled/disabled state |
| `quality_runs` | One row per detection run with scores and counts |
| `rule_results` | Per-rule result, evidence, and failed keys |
| `quarantine_records` | Failed records retained with raw payload and reason |

The seeded run creates 28 quarantine records, including duplicate source rows,
foreign-key failures, cross-layer date/user differences, and the missing ADS
partition. Table-level checks such as freshness and volume remain in
`rule_results` because they do not map to a single source row.

```bash
curl http://127.0.0.1:8000/finance/quarantine
curl "http://127.0.0.1:8000/finance/quarantine?table=ods_transactions&rule_id=FIN-PK-003"
curl "http://127.0.0.1:8000/finance/quarantine?severity=HIGH&status=OPEN"
curl -OJ http://127.0.0.1:8000/finance/quarantine/export.csv
curl -X PATCH http://127.0.0.1:8000/finance/quarantine/1 \
  -H "Content-Type: application/json" \
  -d '{"status":"ACKNOWLEDGED"}'
```

CSV export neutralizes spreadsheet formulas by prefixing cells that begin with
`=`, `+`, `-`, or `@`.

## Financial Agent

The finance agent exposes exactly eight tools:

| Tool | Purpose |
| --- | --- |
| `get_table_schema` | Table, layer, primary key, and row count |
| `profile_dataset` | Pandas profile for one table |
| `run_quality_checks` | Deterministic rules, persisted run |
| `compare_table_counts` | Same-grain row-count comparison |
| `detect_data_drift` | Numeric or categorical window drift |
| `analyze_failed_records` | Grouped quarantine evidence |
| `generate_quality_report` | Quality + consistency + failed-rule summary |
| `suggest_data_fix` | Read-only remediation options |

`POST /finance/agent/query`:

```bash
curl -X POST http://127.0.0.1:8000/finance/agent/query \
  -H "Content-Type: application/json" \
  -d '{"question":"分析金融交易数据质量并给出修复建议"}'
```

Without `OPENAI_API_KEY`, the agent still runs the deterministic analysis and
returns `status=DEGRADED` with `fallback_status=llm_disabled`. It never returns an
empty report and never performs calculations through the model. The model may only
select tools and explain evidence; every citation must resolve to a real `rule_id`
or `run_id`, and every suggestion is marked `read_only`.

Agent execution logs are stored in `agent_execution_logs` and can be queried through
`/finance/agent/runs`.

## Finance Dashboard

Open `http://127.0.0.1:8000/finance/dashboard` for the industrial-style dashboard:

| Page | Content |
| --- | --- |
| Overview | score, rule pass rate, anomalies, table/layer scores, trend, recent runs, consistency |
| Quality | manual trigger, run history, per-rule result, failed keys, evidence |
| Quarantine | filters, detail payloads, status updates, CSV export |
| Consistency | ODS/DWD/DWS/ADS checks, metrics, difference keys, reason candidates, lineage |
| Agent | question form, final answer, citations, suggestions, tool trace |

The UI is plain HTML/CSS/JavaScript with inline SVG charts. It uses the same FastAPI
endpoints as the API clients, so there is no separate frontend build or server.

## Optional LLM Agent

The legacy tool-calling agent is enabled only when `OPENAI_API_KEY` is configured:

```bash
export OPENAI_API_KEY=...
export OPENAI_BASE_URL=https://api.openai.com/v1
export OPENAI_MODEL=gpt-4o-mini
```

Without a key, `/agent-report` returns a disabled report instead of failing. The
deterministic report remains the source of truth. The LLM selects tools and explains
evidence; it never performs the calculations.

## Project Layout

```text
app/
  agent.py                  Deterministic report orchestration
  business_data.py          Bounded CSV upload adapter
  business_rules.py         Source-cited business-rule retrieval
  checks.py                 Legacy deterministic checks
  consistency_checker.py    ODS/DWD/DWS/ADS reconciliation
  data.py                   Built-in demo datasets
  data_lineage.py           Lineage graph and impact analysis
  database.py               SQLite plumbing and read-only connections
  dashboard.py              Browser dashboard
  financial_agent.py        Finance agent loop, fallback, and verifier
  financial_api.py          /finance router
  financial_checks.py       Finance rule engine and scoring
  financial_data.py         Finance warehouse catalog and bootstrap
  finance_dashboard.py      Finance dashboard aggregation and HTML app
  financial_profiler.py     Pandas profiling
  financial_toolbox.py      8 read-only finance agent tools
  agent_store.py            Durable agent execution logs
  main.py                   FastAPI application
  models.py                 Pydantic contracts
  postgres_adapter.py       Optional read-only PostgreSQL adapter
  profiler.py               Legacy column profiling
  quality_rules.py          Finance rule catalog
  quality_store.py          Durable quality metadata persistence
  quarantine.py             Quarantine construction/query/CSV export
  sql_checks.py             SQL rule implementations
  tool_agent.py             LLM tool-calling loop
  traces.py                 Run trace store
  verifier.py               Report verifier
data/finance/               Seed CSVs, SQL schema/ETL, fault catalog
docs/                       Architecture, spec, API contract, case study
evals/                      Deterministic evaluation scenarios
examples/                   Support-ticket and PostgreSQL demo fixtures
scripts/                    Seed/build/verification scripts
tests/                      Pytest suite
```

## Testing

```bash
python -m pytest
```

The core suite covers the legacy report pipeline, API contracts, traces, verifier,
PostgreSQL adapter, finance rule engine, Pandas profiling, cross-layer consistency,
data lineage, durable quality metadata, quarantine queries/exports, the finance
agent’s tools, fallback, citations, and log persistence, and the finance dashboard
summary/pages.

Generated verification artifacts:

- [API smoke report](docs/api-smoke-report.md)
- [Performance baseline](docs/performance-baseline.md)
- [Business impact](docs/business-impact.json)

## Configuration

Copy `.env.example` and set only the values you need. The app reads environment
variables from the process (it does not auto-load `.env`).

| Variable | Default | Purpose |
| --- | --- | --- |
| `FINANCE_DB_PATH` | `.data/financial_quality.sqlite` | Warehouse, quality metadata, quarantine, agent logs |
| `FINANCE_AUTO_SEED` | `1` | Build the demo warehouse on first use |
| `TRACE_DB_PATH` | unset | Optional legacy trace SQLite |
| `OPENAI_API_KEY` | unset | Enables the optional LLM agent |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible endpoint |
| `OPENAI_MODEL` | `gpt-4o-mini` | Model name |
| `ENABLE_POSTGRES_ADAPTER` | `false` | Optional legacy PostgreSQL demo |
| `POSTGRES_DSN` | unset | Read-only PostgreSQL DSN |

## Docker

```bash
docker build -t financial-data-quality-agent .
docker run --rm \
  -p 8000:8000 \
  -v financial-dq-data:/app/.data \
  financial-data-quality-agent
```

The image runs as a non-root user, includes the finance seed data and SQL files,
persists SQLite data under `/app/.data`, and exposes a container health check on
`/health`.

`docker compose up --build` additionally starts the optional read-only PostgreSQL
demo and mounts a named volume for `/app/.data`.

See [deployment.md](docs/deployment.md) for environment variables, persistence,
smoke checks, and troubleshooting.

## Roadmap

- **Phase 1 (done)**: finance ODS/DWD warehouse, SQL rule engine, Pandas profiling,
  `/finance` API
- **Phase 2 (done)**: DWS/ADS layers, cross-layer consistency, data lineage
- **Phase 3 (done)**: SQLite persistence for rules, runs, rule results, and
  quarantine records; quarantine query/status/CSV APIs
- **Phase 4 (done)**: finance tool-calling agent with 8 read-only tools,
  deterministic fallback, report verification, and durable execution logs
- **Phase 5 (done)**: finance dashboard overview, quality, quarantine, consistency,
  and agent pages
- **Phase 6 (done)**: documentation, deployment files, Docker/Compose, CI, and final
  regression

## Safety and Scope

- No warehouse credentials are required for the default path.
- Uploaded CSV files are processed per request and are not persisted.
- The PostgreSQL adapter is disabled by default, read-only, row-limited, and rejects
  write statements.
- Finance checks and profiling use read-only SQLite connections.
- No endpoint modifies production business data.
- LLM calls are opt-in and never replace deterministic checks.

## Attribution

This project is a secondary development of the open-source
[Data Quality Agent](https://github.com/sunnnn2005/data-quality-agent) project.
The original deterministic quality pipeline, API, traces, and agent loop are retained;
the financial warehouse and SQL rule engine are added on top.

## License

MIT
