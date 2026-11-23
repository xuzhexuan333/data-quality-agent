from __future__ import annotations

import pytest

from app.financial_checks import FinancialQualityEngine
from app.quarantine import QuarantineService, build_quarantine_records


def persisted_run(seeded_repo):
    run = FinancialQualityEngine(seeded_repo).run()
    return seeded_repo.persist_quality_run(run)


def test_build_quarantine_records_retains_source_payloads(seeded_repo):
    run = FinancialQualityEngine(seeded_repo).run()
    records = build_quarantine_records(seeded_repo, run)

    assert len(records) == 28
    by_rule: dict[str, list] = {}
    for record in records:
        by_rule.setdefault(record.rule_id, []).append(record)

    duplicate = by_rule["FIN-PK-003"][0]
    assert duplicate.record_key == "TXN000001"
    assert duplicate.record["record_count"] == 2
    assert len(duplicate.record["records"]) == 2

    foreign_key = by_rule["FIN-FK-009"][0]
    assert foreign_key.record_key == "TXN000017"
    assert foreign_key.record["user_id"] == "U9999"
    assert foreign_key.layer == "ods"

    cross_layer = by_rule["FIN-XCHK-101"][0]
    assert cross_layer.record["kind"] == "cross_layer_difference"
    assert cross_layer.record_key == "2026-07-30|USD"
    assert cross_layer.layer == "dwd"

    assert all(record.run_id == run.run_id for record in records)
    assert all(record.status == "OPEN" for record in records)


def test_quarantine_query_filters_and_pagination(seeded_repo):
    run = persisted_run(seeded_repo)
    service = QuarantineService(seeded_repo)

    total, items = service.list_records(limit=10)
    assert total == 28
    assert len(items) == 10

    ods_total, ods_items = service.list_records(table_name="ods_transactions")
    assert ods_total == 9
    assert all(item.table_name == "ods_transactions" for item in ods_items)

    rule_total, rule_items = service.list_records(rule_id="FIN-XCHK-108")
    assert rule_total == 1
    assert rule_items[0].record_key == "2026-08-05"

    high_total, high_items = service.list_records(severity="HIGH")
    assert high_total == len(high_items)
    assert all(item.severity.value == "HIGH" for item in high_items)

    run_total, run_items = service.list_records(run_id=run.run_id)
    assert run_total == 28
    assert len(run_items) == 28

    date_total, _ = service.list_records(
        date_from=run.finished_at.date(),
        date_to=run.finished_at.date(),
    )
    assert date_total == 28

    page_total, page_items = service.list_records(limit=5, offset=25)
    assert page_total == 28
    assert len(page_items) == 3

    assert service.list_records(rule_id="FIN-NOT-EXIST")[0] == 0


def test_quarantine_status_update(seeded_repo):
    persisted_run(seeded_repo)
    service = QuarantineService(seeded_repo)
    _, items = service.list_records(limit=1)
    record_id = items[0].id

    updated = service.update_status(record_id, "acknowledged")
    assert updated is not None
    assert updated.status == "ACKNOWLEDGED"

    assert service.update_status(999999, "IGNORED") is None
    with pytest.raises(ValueError, match="Unknown quarantine status"):
        service.update_status(record_id, "INVALID")


def test_quarantine_csv_export_escapes_formula_values(seeded_repo):
    run = persisted_run(seeded_repo)
    with seeded_repo.db.connection() as connection:
        connection.execute(
            """
            INSERT INTO quarantine_records (
                run_id, rule_id, rule_name, table_name, layer, record_key,
                record_json, reason, severity, discovered_at, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run.run_id,
                "FIN-PK-003",
                "Transaction primary key is unique",
                "ods_transactions",
                "ods",
                "=cmd|calc",
                '{"note": "formula"}',
                "formula injection test",
                "HIGH",
                run.finished_at.isoformat(),
                "OPEN",
            ),
        )

    csv_text = QuarantineService(seeded_repo).export_csv(rule_id="FIN-PK-003")
    lines = csv_text.splitlines()

    assert lines[0].startswith("id,run_id,rule_id")
    assert any("'=cmd|calc" in line for line in lines[1:])
    assert all(not line.split(",")[6].startswith("=") for line in lines[1:] if len(line.split(",")) > 6)
