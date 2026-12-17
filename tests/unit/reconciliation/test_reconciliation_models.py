from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
import sqlalchemy
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.core.database import Base
from src.core.model_registry import load_models
from src.reconciliation.models import (
    ReconciliationDifferenceRecord,
    ReconciliationReportRecord,
    SettlementRecord,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def reconciliation_engine() -> Iterator[Engine]:
    engine = create_engine("sqlite+pysqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection: sqlite3.Connection, _record: object) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(
        engine,
        tables=[
            ReconciliationReportRecord.__table__,
            SettlementRecord.__table__,
            ReconciliationDifferenceRecord.__table__,
        ],
    )
    try:
        yield engine
    finally:
        engine.dispose()


def test_reconciliation_table_and_column_names(
    reconciliation_engine: Engine,
) -> None:
    inspector = inspect(reconciliation_engine)

    assert set(inspector.get_table_names()) == {
        "reconciliation_reports",
        "settlement_records",
        "reconciliation_differences",
    }
    assert {column["name"] for column in inspector.get_columns("reconciliation_reports")} == {
        "id",
        "report_date",
        "biller_code",
        "matched_count",
        "difference_count",
        "created_at",
    }
    assert {column["name"] for column in inspector.get_columns("settlement_records")} == {
        "id",
        "report_id",
        "biller_code",
        "biller_transaction_id",
        "reference",
        "amount",
        "status",
        "paid_at",
        "settlement_date",
    }
    assert {
        column["name"]
        for column in inspector.get_columns("reconciliation_differences")
    } == {
        "id",
        "report_id",
        "payment_id",
        "biller_transaction_id",
        "difference_type",
        "details",
    }


def test_report_defaults_are_persisted(reconciliation_engine: Engine) -> None:
    with Session(reconciliation_engine) as session:
        report = ReconciliationReportRecord(
            report_date=date(2026, 12, 10),
            biller_code="ELECTROCO",
        )
        session.add(report)
        session.commit()

        assert report.matched_count == 0
        assert report.difference_count == 0
        assert report.created_at is not None


def test_settlement_record_requires_existing_report(reconciliation_engine: Engine) -> None:
    with Session(reconciliation_engine) as session:
        session.add(
            SettlementRecord(
                report_id=uuid.uuid4(),
                biller_code="ELECTROCO",
                biller_transaction_id="EC-TX-000001",
                reference="PL-20261210-000123",
                amount=Decimal("350.00"),
                status="PAID",
                paid_at=datetime(2026, 12, 10, 9, 30, tzinfo=UTC),
                settlement_date=date(2026, 12, 10),
            )
        )
        with pytest.raises(sqlalchemy.exc.IntegrityError):
            session.commit()


def test_deleting_report_cascades_to_child_records(
    reconciliation_engine: Engine,
) -> None:
    with Session(reconciliation_engine) as session:
        report = ReconciliationReportRecord(
            report_date=date(2026, 12, 10),
            biller_code="ELECTROCO",
        )
        session.add(report)
        session.flush()
        session.add_all(
            [
                SettlementRecord(
                    report_id=report.id,
                    biller_code="ELECTROCO",
                    biller_transaction_id="EC-TX-000001",
                    reference="PL-20261210-000123",
                    amount=Decimal("350.00"),
                    status="PAID",
                    paid_at=datetime(2026, 12, 10, 9, 30, tzinfo=UTC),
                    settlement_date=date(2026, 12, 10),
                ),
                ReconciliationDifferenceRecord(
                    report_id=report.id,
                    difference_type="STATUS_MISMATCH",
                ),
            ]
        )
        session.commit()

        session.delete(report)
        session.commit()

        assert session.query(SettlementRecord).count() == 0
        assert session.query(ReconciliationDifferenceRecord).count() == 0


def test_models_are_registered_by_load_models() -> None:
    load_models()

    assert "reconciliation_reports" in Base.metadata.tables
    assert "settlement_records" in Base.metadata.tables
    assert "reconciliation_differences" in Base.metadata.tables
