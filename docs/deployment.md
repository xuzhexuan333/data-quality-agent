# Deployment Guide

The project runs locally with the default SQLite finance warehouse. Docker is optional
and the legacy read-only PostgreSQL demo is optional too.

## Requirements

- Python 3.11+ (CI uses 3.12)
- `pip`
- Optional: Docker 24+ and Docker Compose v2

## Local Run

```powershell
conda activate data-quality-agent
cd E:\workspace\data-quality-agent

pip install -r requirements.txt -r requirements-dev.txt
python scripts/build_finance_warehouse.py
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Verify:

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/finance/catalog
curl -X POST http://127.0.0.1:8000/finance/quality-runs \
  -H "Content-Type: application/json" \
  -d '{"trigger":"manual"}'
```

Open:

- Finance dashboard: `http://127.0.0.1:8000/finance/dashboard`
- Legacy dashboard: `http://127.0.0.1:8000/dashboard`
- OpenAPI docs: `http://127.0.0.1:8000/docs`

## Environment Variables

Copy `.env.example` to `.env` and edit. The application reads environment variables
from the process; it does not automatically load `.env` files.

| Variable | Default | Purpose |
| --- | --- | --- |
| `FINANCE_DB_PATH` | `.data/financial_quality.sqlite` | Finance warehouse, quality metadata, quarantine, and agent logs |
| `FINANCE_AUTO_SEED` | `1` | Seed ODS/DWD/DWS/ADS on first use |
| `TRACE_DB_PATH` | unset | Optional SQLite persistence for legacy run traces |
| `OPENAI_API_KEY` | unset | Enables the optional LLM agent; empty means deterministic fallback |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible endpoint |
| `OPENAI_MODEL` | `gpt-4o-mini` | Model name |
| `LLM_TIMEOUT_SECONDS` | `8` | LLM request timeout |
| `LLM_MAX_RETRIES` | `2` | LLM retry count |
| `ENABLE_POSTGRES_ADAPTER` | `false` | Enables the legacy read-only PostgreSQL demo |
| `POSTGRES_DSN` | unset | Read-only PostgreSQL DSN |

No real secrets are committed. `.env` is ignored by Git.

## Docker

Build:

```bash
docker build -t financial-data-quality-agent .
```

Run:

```bash
docker run --rm \
  -p 8000:8000 \
  -v financial-dq-data:/app/.data \
  -e OPENAI_API_KEY="" \
  financial-data-quality-agent
```

The image:

- runs as a non-root `appuser`
- exposes port `8000`
- stores SQLite data under `/app/.data`
- has a container health check on `/health`

Verify:

```bash
docker run --rm -d --name financial-dq -p 8000:8000 financial-data-quality-agent
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/finance/catalog
docker stop financial-dq
```

## Docker Compose

```bash
docker compose up --build
```

This starts:

- `api` on `http://127.0.0.1:8000`
- optional `postgres` on `127.0.0.1:5433` for the legacy support-ticket demo

The API uses a named `finance-data` volume for `/app/.data`, so quality runs and
quarantine records survive container recreation. The finance warehouse does not
depend on PostgreSQL.

To stop and keep data:

```bash
docker compose down
```

To reset all persisted demo data:

```bash
docker compose down -v
```

## Persistence and Rebuild

The finance database is created lazily on the first `/finance/*` request. It
contains:

- ODS/DWD/DWS/ADS warehouse tables
- `quality_rules`, `quality_runs`, `rule_results`
- `quarantine_records`
- `agent_execution_logs`

Rebuild the deterministic seed and derived layers:

```bash
python scripts/build_finance_warehouse.py
```

The script recreates ODS/DWD from committed CSVs and rebuilds DWS/ADS/SQL schemas.
Quality metadata is preserved unless the database file is removed.

To reset locally:

```bash
rm -rf .data
python scripts/build_finance_warehouse.py
```

## Health and Smoke Checks

```bash
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/finance/dashboard/summary
curl -fsS http://127.0.0.1:8000/finance/consistency
curl -fsS http://127.0.0.1:8000/finance/lineage
```

Expected default seed behavior:

- 24 quality rules
- score `13`
- 28 quarantine records
- consistency: 2 pass / 6 fail
- agent without a key: `DEGRADED` with a complete deterministic report

## Tests

```bash
python -m pytest -q
```

The test suite uses temporary SQLite files and does not call a real LLM.

CI runs the suite plus:

- finance warehouse build
- OpenAPI contract generation
- API smoke report
- support-ticket verifier
- business-impact verifier
- Docker image build and container health check

## Troubleshooting

### `No usable temporary directory`

On restricted Windows environments, point `TEMP`/`TMP` at a writable workspace
directory before running tests:

```powershell
$env:TEMP = "E:\workspace\data-quality-agent\.tmp"
$env:TMP = "E:\workspace\data-quality-agent\.tmp"
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
python -m pytest
```

### Docker daemon unavailable

Start Docker Desktop and confirm:

```bash
docker info
```

### Port already in use

Use another host port while keeping container port `8000`:

```bash
docker run --rm -p 8010:8000 financial-data-quality-agent
```

### Database locked

The demo uses short-lived SQLite connections. If a custom process holds a write
transaction, wait for it to finish or point `FINANCE_DB_PATH` at another file.

## Safety Boundaries

- Quality rules, profiling, consistency, lineage, and agent reads use read-only
  SQLite connections.
- The agent never writes business records.
- `suggest_data_fix` returns advisory text only.
- The PostgreSQL adapter is disabled by default and rejects write statements.
- CSV exports neutralize formula-leading cells.
