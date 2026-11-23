# Finance Seed Fault Catalog (Phase 1)

The Phase 1 seed is deterministic (`scripts/build_finance_seed.py`, seed `20260808`) and intentionally contains one controlled defect per rule family. The table below is the contract used by `tests/test_financial_checks.py`.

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

`dwd_transactions` deliberately de-duplicates the ODS duplicate row, which gives the Phase 2 ODS/DWD consistency checker a real, explainable count difference (299 vs 298).

## Determinism

- Fixed `as_of = 2026-08-08T12:00:00Z`.
- Fixed random seed and fixed date schedule.
- No `datetime.now()` participates in rule evaluation.
- Re-running `python scripts/build_finance_seed.py` produces the same CSVs.
