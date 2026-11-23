# Finance Seed Fault Catalog (Phase 1 + Phase 2)

The seed is deterministic (`scripts/build_finance_seed.py`, seed `20260808`) and intentionally contains controlled defects per rule family. The table below is the contract used by `tests/test_financial_checks.py` and `tests/test_consistency_checker.py`.

| Rule | Table | Defect | Expected record key |
| --- | --- | --- | --- |
| `FIN-TYP-002` | `ods_transactions` | `amount = "abc"` | `TXN000012` |
| `FIN-PK-003` | `ods_transactions` | duplicate `transaction_id` | `TXN000001` (2 rows) |
| `FIN-NN-004` | `ods_transactions` | empty `user_id` | `TXN000011` |
| `FIN-RNG-005` | `ods_transactions` | negative amount | `TXN000013` |
| `FIN-RNG-006` | `ods_transactions` | amount above 5,000,000 | `TXN000014` |
| `FIN-ENM-007` | `ods_transactions` | invalid status `SUCCESSX` | `TXN000015` |
| `FIN-ENM-008` | `ods_transactions` | invalid currency `GBP` | `TXN000016` |
| `FIN-FK-009` | `ods_transactions` | user `U9999` does not exist | `TXN000017` |
| `FIN-FK-010` | `ods_transactions` | account belongs to another user | `TXN000018` |
| `FIN-FRE-011` | `ods_transactions` | newest transaction is 36 hours old | table-level |
| `FIN-VOL-012` | `ods_transactions` | latest day has 18 rows vs 40.14 prior average | table-level |
| `FIN-SCD-013` | `dwd_users` | two current versions for `U0002` | `U0002` |
| `FIN-SCD-014` | `dwd_users` | `valid_from > valid_to` for `U0004` | `U0004:1` |
| `FIN-SCD-015` | `dwd_users` | overlapping versions for `U0003` | `U0003:1` |
| `FIN-ACC-016` | `ods_accounts` | invalid status and negative balance | `A0060` |

## Layer counts

| Layer | Table | Rows |
| --- | --- | ---: |
| ODS | `ods_users` | 40 |
| ODS | `ods_accounts` | 61 |
| ODS | `ods_transactions` | 299 |
| DWD | `dwd_users` | 45 |
| DWD | `dwd_accounts` | 61 |
| DWD | `dwd_transactions` | 298 |
| DWS | `dws_daily_transaction_summary` | 32 |
| DWS | `dws_user_transaction_stats` | 41 |
| ADS | `ads_daily_transaction_summary` | 28 |
| ADS | `ads_user_transaction_stats` | 40 |

`dwd_transactions` deliberately de-duplicates the ODS duplicate row, which gives the
ODS/DWD consistency checker a real, explainable count difference (299 vs 298).

## Phase 2 cross-layer defects

DWS is derived cleanly from DWD, so `FIN-XCHK-103` and `FIN-XCHK-104` pass. The
controlled defects live in the ADS publication step (`004_ads.sql`):

| Check | Defect | Expected failed keys |
| --- | --- | --- |
| `FIN-XCHK-101` / `102` | ODS duplicate removed by DWD de-duplication | `2026-07-30\|USD` |
| `FIN-XCHK-105` / `106` | ADS omits the entire `2026-08-05` partition | `2026-08-05\|CNY`, `2026-08-05\|EUR`, `2026-08-05\|HKD`, `2026-08-05\|USD` |
| `FIN-XCHK-105` / `106` | `2026-08-06 / CNY` uses the SUCCESS-only filter | `2026-08-06\|CNY` |
| `FIN-XCHK-107` | ADS omits user `U0002` | `U0002` |
| `FIN-XCHK-107` | ADS user `U0001` uses the SUCCESS-only filter | `U0001` |
| `FIN-XCHK-108` | ADS is missing the `2026-08-05` date partition | `2026-08-05` |

Default consistency summary: **8 checks, 2 pass, 6 fail**.

## Phase 3 quarantine expectations

The default full run writes **28 quarantine records**:

- 9 ODS transaction rule failures (including the duplicate key, which retains both
  source rows)
- 1 ODS account failure
- 3 DWD SCD2 failures
- 15 cross-layer failures (ODS/DWD duplicate difference, five ADS daily keys,
  two ADS user keys, one missing partition)

Table-level freshness and volume failures have no single source row and therefore
remain in `rule_results` rather than `quarantine_records`. Cross-layer failures are
stored as synthetic payloads containing the source/target tables, metrics, and
sample differences.

## Phase 4 agent expectations

Without an LLM key, the finance agent runs a deterministic tool sequence and returns:

- `status = DEGRADED`
- `fallback_status = llm_disabled`
- a complete quality report with 13/100 score and 28 quarantine records
- cross-layer consistency status `FAIL`
- citations for the real run and failed rule ids
- read-only remediation suggestions

Agent execution logs are stored in `agent_execution_logs` and survive restarts.

## Determinism

- Fixed `as_of = 2026-08-08T12:00:00Z`.
- Fixed random seed and fixed date schedule.
- No `datetime.now()` participates in rule evaluation.
- Re-running `python scripts/build_finance_seed.py` produces the same CSVs.
