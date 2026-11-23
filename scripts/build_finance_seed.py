"""Generate the deterministic Phase 1 finance warehouse seed CSV files.

The seed intentionally contains a controlled set of data-quality defects so the
rule engine, quarantine, and dashboard work has real evidence to point at.
Run with: python scripts/build_finance_seed.py
"""

from __future__ import annotations

import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "data" / "finance"
ODS_DIR = OUTPUT_DIR / "ods"
DWD_DIR = OUTPUT_DIR / "dwd"

SEED = 20260808
AS_OF = datetime(2026, 8, 8, 12, 0)
CITIES = ["Shanghai", "Beijing", "Shenzhen", "Hangzhou", "Chengdu", "Guangzhou"]
LEVELS = ["BRONZE", "SILVER", "GOLD", "PLATINUM"]
ACCOUNT_TYPES = ["SAVINGS", "CHECKING", "CREDIT"]
CURRENCIES = ["CNY", "USD", "EUR", "HKD"]
TX_STATUSES = ["SUCCESS", "SUCCESS", "SUCCESS", "SUCCESS", "FAILED", "PENDING", "REFUNDED"]
TX_TYPES = ["PAYMENT", "TRANSFER", "WITHDRAW", "DEPOSIT"]
CHANNELS = ["APP", "WEB", "ATM", "BRANCH"]


def _fmt(value: object) -> str:
    if value is None:
        return ""
    return str(value)


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: _fmt(row.get(key)) for key in fieldnames})


def build_users() -> list[dict[str, object]]:
    rows = []
    for index in range(1, 41):
        created = datetime(2024, 1, 1) + timedelta(days=index * 7)
        rows.append(
            {
                "user_id": f"U{index:04d}",
                "user_name": f"Synthetic User {index:04d}",
                "city": CITIES[index % len(CITIES)],
                "user_level": LEVELS[index % len(LEVELS)],
                "status": "INACTIVE" if index % 19 == 0 else "ACTIVE",
                "created_at": created.strftime("%Y-%m-%dT%H:%M:%S"),
                "updated_at": "2026-08-01T09:00:00",
            }
        )
    return rows


def build_accounts(users: list[dict[str, object]]) -> tuple[list[dict[str, object]], dict[str, list[str]]]:
    rows: list[dict[str, object]] = []
    account_by_user: dict[str, list[str]] = {}
    user_ids = [str(user["user_id"]) for user in users]
    for index in range(1, 61):
        user_id = user_ids[(index - 1) % len(user_ids)]
        account_id = f"A{index:04d}"
        currency = "CNY"
        if index % 7 == 0:
            currency = "USD"
        elif index % 11 == 0:
            currency = "EUR"
        elif index % 13 == 0:
            currency = "HKD"
        status = "ACTIVE"
        if index % 17 == 0:
            status = "FROZEN"
        elif index % 23 == 0:
            status = "CLOSED"
        rows.append(
            {
                "account_id": account_id,
                "user_id": user_id,
                "account_type": ACCOUNT_TYPES[index % len(ACCOUNT_TYPES)],
                "currency": currency,
                "balance": round(500 + (index * 137.25) % 90_000, 2),
                "status": status,
                "opened_at": (datetime(2024, 2, 1) + timedelta(days=index * 5)).strftime("%Y-%m-%dT%H:%M:%S"),
                "updated_at": "2026-08-06T10:00:00",
            }
        )
        account_by_user.setdefault(user_id, []).append(account_id)

    # A dedicated account for the dangling-user transaction so FIN-FK-009 can fail
    # without also triggering the account-ownership rule.
    rows.append(
        {
            "account_id": "A9999",
            "user_id": "U9999",
            "account_type": "CHECKING",
            "currency": "CNY",
            "balance": 0.0,
            "status": "ACTIVE",
            "opened_at": "2026-01-01T00:00:00",
            "updated_at": "2026-08-06T10:00:00",
        }
    )
    account_by_user["U9999"] = ["A9999"]

    # Controlled account-rule defects: invalid enum value and negative balance.
    for row in rows:
        if row["account_id"] == "A0060":
            row["status"] = "LOCKED"
            row["balance"] = -100.0

    return rows, account_by_user


def build_transactions(
    users: list[dict[str, object]],
    accounts: list[dict[str, object]],
    account_by_user: dict[str, list[str]],
) -> list[dict[str, object]]:
    rng = random.Random(SEED)
    user_ids = [str(user["user_id"]) for user in users]
    currency_by_account = {str(account["account_id"]): str(account["currency"]) for account in accounts}
    owner_by_account = {str(account["account_id"]): str(account["user_id"]) for account in accounts}

    rows: list[dict[str, object]] = []
    sequence = 0
    schedule: list[tuple[str, int]] = []
    for offset in range(7):
        schedule.append(((datetime(2026, 7, 30) + timedelta(days=offset)).strftime("%Y-%m-%d"), 40))
    schedule.append(("2026-08-06", 18))

    for day, count in schedule:
        for _ in range(count):
            sequence += 1
            user_id = rng.choice(user_ids)
            account_id = rng.choice(account_by_user[user_id])
            hour = rng.randint(0, 22)
            minute = rng.randint(0, 59)
            timestamp = f"{day}T{hour:02d}:{minute:02d}:00"
            rows.append(
                {
                    "transaction_id": f"TXN{sequence:06d}",
                    "user_id": user_id,
                    "account_id": account_id,
                    "amount": round(rng.uniform(10, 5_000), 2),
                    "currency": currency_by_account.get(account_id, "CNY"),
                    "transaction_type": rng.choice(TX_TYPES),
                    "status": rng.choice(TX_STATUSES),
                    "channel": rng.choice(CHANNELS),
                    "transaction_time": timestamp,
                    "updated_at": timestamp,
                }
            )

    # Make the newest timestamp stale relative to FIN_AS_OF (2026-08-08T12:00Z).
    rows[-1]["transaction_time"] = "2026-08-06T23:59:00"
    rows[-1]["updated_at"] = "2026-08-06T23:59:00"

    # 1) Duplicate primary key: append an exact business-key duplicate.
    duplicate = dict(rows[0])
    duplicate["updated_at"] = "2026-07-30T00:01:00"
    rows.append(duplicate)

    # 2) Missing required field.
    rows[10]["user_id"] = None

    # 3) Type error: amount is not numeric.
    rows[11]["amount"] = "abc"

    # 4) Negative amount.
    rows[12]["amount"] = -99.0

    # 5) Abnormally large amount.
    rows[13]["amount"] = 8_000_000.0

    # 6) Invalid transaction status.
    rows[14]["status"] = "SUCCESSX"

    # 7) Invalid currency enum.
    rows[15]["currency"] = "GBP"

    # 8) Dangling user id, with an account owned by the same (missing) user.
    rows[16]["user_id"] = "U9999"
    rows[16]["account_id"] = "A9999"

    # 9) Account ownership mismatch: A0001 belongs to U0001, not U0002.
    rows[17]["user_id"] = "U0002"
    rows[17]["account_id"] = "A0001"
    assert owner_by_account["A0001"] == "U0001"

    return rows


def build_dwd_users(users: list[dict[str, object]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for user in users:
        user_id = str(user["user_id"])
        base = dict(user)
        if user_id == "U0001":
            rows.append({**base, "valid_from": "2025-01-01T00:00:00", "valid_to": "2026-01-01T00:00:00", "is_current": 0, "version": 1})
            rows.append({**base, "valid_from": "2026-01-01T00:00:00", "valid_to": None, "is_current": 1, "version": 2})
        elif user_id == "U0002":
            # Two current versions but non-overlapping ranges: only FIN-SCD-013 fails.
            rows.append({**base, "valid_from": "2025-01-01T00:00:00", "valid_to": "2026-01-01T00:00:00", "is_current": 0, "version": 1})
            rows.append({**base, "valid_from": "2026-01-01T00:00:00", "valid_to": "2026-06-01T00:00:00", "is_current": 1, "version": 2})
            rows.append({**base, "valid_from": "2026-06-01T00:00:00", "valid_to": None, "is_current": 1, "version": 3})
        elif user_id == "U0003":
            # Overlapping versions: FIN-SCD-015 fails.
            rows.append({**base, "valid_from": "2025-01-01T00:00:00", "valid_to": "2026-03-01T00:00:00", "is_current": 0, "version": 1})
            rows.append({**base, "valid_from": "2026-01-01T00:00:00", "valid_to": None, "is_current": 1, "version": 2})
        elif user_id == "U0004":
            # Inverted effective range: FIN-SCD-014 fails.
            rows.append({**base, "valid_from": "2026-05-01T00:00:00", "valid_to": "2026-01-01T00:00:00", "is_current": 1, "version": 1})
        elif user_id == "U0005":
            rows.append({**base, "valid_from": "2025-01-01T00:00:00", "valid_to": "2025-06-01T00:00:00", "is_current": 0, "version": 1})
            rows.append({**base, "valid_from": "2025-06-01T00:00:00", "valid_to": None, "is_current": 1, "version": 2})
        else:
            rows.append({**base, "valid_from": "2025-01-01T00:00:00", "valid_to": None, "is_current": 1, "version": 1})
    return rows


def main() -> None:
    users = build_users()
    accounts, account_by_user = build_accounts(users)
    transactions = build_transactions(users, accounts, account_by_user)
    dwd_users = build_dwd_users(users)

    _write_csv(
        ODS_DIR / "users.csv",
        ["user_id", "user_name", "city", "user_level", "status", "created_at", "updated_at"],
        users,
    )
    _write_csv(
        ODS_DIR / "accounts.csv",
        ["account_id", "user_id", "account_type", "currency", "balance", "status", "opened_at", "updated_at"],
        accounts,
    )
    _write_csv(
        ODS_DIR / "transactions.csv",
        [
            "transaction_id",
            "user_id",
            "account_id",
            "amount",
            "currency",
            "transaction_type",
            "status",
            "channel",
            "transaction_time",
            "updated_at",
        ],
        transactions,
    )
    _write_csv(
        DWD_DIR / "users.csv",
        [
            "user_id",
            "user_name",
            "city",
            "user_level",
            "status",
            "valid_from",
            "valid_to",
            "is_current",
            "version",
            "updated_at",
        ],
        dwd_users,
    )

    print(f"ods users: {len(users)}")
    print(f"ods accounts: {len(accounts)}")
    print(f"ods transactions: {len(transactions)}")
    print(f"dwd users: {len(dwd_users)}")


if __name__ == "__main__":
    main()
