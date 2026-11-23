# Roadmap

The financial data-quality platform is feature-complete for Phases 1–6. Future work
should keep the same boundaries: Python/SQL computes, LLM explains, and no endpoint
writes production business data.

## Completed

- Phase 1: ODS/DWD warehouse, SQL rule engine, Pandas profiling
- Phase 2: DWS/ADS layers, cross-layer consistency, data lineage
- Phase 3: SQLite quality metadata and quarantine workflow
- Phase 4: finance agent with 8 read-only tools, deterministic fallback, execution logs
- Phase 5: finance dashboard
- Phase 6: documentation, deployment, CI, and regression

## Near Term

- Add a rule configuration UI backed by the existing `quality_rules` table.
- Add more deterministic finance scenarios (late-arriving facts, currency conversion, duplicate accounts).
- Add scheduled quality-run examples using cron or a task runner.
- Add API pagination and filtering examples to the dashboard.
- Add a compact data-contract page for the finance catalog.

## Medium Term

- Add read-only warehouse adapters (PostgreSQL/MySQL) behind explicit configuration.
- Add a SQL dialect layer for cross-warehouse rule templates.
- Add configurable severity and threshold overrides per environment.
- Add exportable incident reports that combine quality, quarantine, lineage, and consistency.
- Add richer dashboard trend comparisons across datasets and rule families.

## Long Term

- Add authentication and role-based access for a multi-user deployment.
- Add a scheduler with idempotent run locking.
- Add plugin-style rule registration.
- Add real-model evaluation with cost and latency evidence, while retaining deterministic fallback.

## Contribution Notes

Keep changes reviewable and testable. A good PR should touch one layer: data, rules,
persistence, agent, dashboard, or deployment. New checks need deterministic evidence
and at least one edge-case test.
