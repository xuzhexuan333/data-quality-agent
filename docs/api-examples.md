# Finance API Examples

Start the API:

```bash
uvicorn app.main:app --reload
```

The default demo uses `as_of = 2026-08-08T12:00:00Z` and a deterministic seed with
controlled defects.

## Health and Catalog

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/finance/catalog
curl http://127.0.0.1:8000/finance/catalog?layer=dws
```

## Rules

```bash
curl http://127.0.0.1:8000/finance/rules
curl "http://127.0.0.1:8000/finance/rules?rule_type=cross_table"
curl -X PATCH http://127.0.0.1:8000/finance/rules/FIN-PK-003 \
  -H "Content-Type: application/json" \
  -d '{"enabled":false}'
```

Rule enabled/disabled state is persisted in SQLite.

## Profile

```bash
curl http://127.0.0.1:8000/finance/tables/ods_transactions/schema
curl http://127.0.0.1:8000/finance/tables/ods_transactions/profile
```

## Quality Run

```bash
curl -X POST http://127.0.0.1:8000/finance/quality-runs \
  -H "Content-Type: application/json" \
  -d '{"trigger":"manual"}'
```

Scoped run:

```bash
curl -X POST http://127.0.0.1:8000/finance/quality-runs \
  -H "Content-Type: application/json" \
  -d '{"tables":["ods_transactions"],"rule_ids":["FIN-PK-003"]}'
```

Read the persisted run:

```bash
curl http://127.0.0.1:8000/finance/quality-runs
curl http://127.0.0.1:8000/finance/quality-runs/<run_id>
```

## Consistency and Lineage

```bash
curl http://127.0.0.1:8000/finance/consistency
curl "http://127.0.0.1:8000/finance/consistency?date_from=2026-08-01&date_to=2026-08-06"
curl http://127.0.0.1:8000/finance/lineage
curl "http://127.0.0.1:8000/finance/lineage/impact?table=ods_transactions"
```

## Quarantine

```bash
curl http://127.0.0.1:8000/finance/quarantine
curl "http://127.0.0.1:8000/finance/quarantine?table=ods_transactions&rule_id=FIN-PK-003"
curl "http://127.0.0.1:8000/finance/quarantine?severity=HIGH&status=OPEN"
curl http://127.0.0.1:8000/finance/quarantine/1
curl -OJ http://127.0.0.1:8000/finance/quarantine/export.csv
curl -X PATCH http://127.0.0.1:8000/finance/quarantine/1 \
  -H "Content-Type: application/json" \
  -d '{"status":"ACKNOWLEDGED"}'
```

## Finance Agent

Without `OPENAI_API_KEY`, the agent runs the deterministic fallback:

```bash
curl -X POST http://127.0.0.1:8000/finance/agent/query \
  -H "Content-Type: application/json" \
  -d '{"question":"分析当前金融数据质量并给出修复建议"}'
```

The response includes:

- `status=DEGRADED`
- `fallback_status=llm_disabled`
- attached quality run and consistency report
- citations for real rule/run IDs
- read-only suggestions
- tool call trace

Read execution logs:

```bash
curl http://127.0.0.1:8000/finance/agent/runs
curl http://127.0.0.1:8000/finance/agent/runs/<agent_run_id>
```

## Dashboard Summary

```bash
curl http://127.0.0.1:8000/finance/dashboard/summary
curl "http://127.0.0.1:8000/finance/dashboard/summary?trend_limit=10"
```

The HTML dashboard uses the same endpoints:

- `/finance/dashboard`
- `/finance/dashboard/quality`
- `/finance/dashboard/quarantine`
- `/finance/dashboard/consistency`
- `/finance/dashboard/agent`
