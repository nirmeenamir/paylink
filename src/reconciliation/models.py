from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, String, Text, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base
from src.shared.money import Money, MoneyType


class ReconciliationReportRecord(Base):
    __tablename__ = "reconciliation_reports"
    __table_args__ = (
        Index(
            "ix_reconciliation_reports_biller_date",
            "biller_code",
            "report_date",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    report_date: Mapped[date] = mapped_column(Date, nullable=False)
    biller_code: Mapped[str] = mapped_column(String(32), nullable=False)
    matched_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    difference_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class SettlementRecord(Base):
    """Persistence follows the settlement CSV instead of the first ER draft.

    biller_code replaces biller_id because the CSV identifies billers by code.
    reference, status, and paid_at preserve fields provided by the settlement CSV.
    report_id links each imported settlement line to its reconciliation report.
    Reports store biller_code because each report belongs to one biller.
    """

    __tablename__ = "settlement_records"
    __table_args__ = (
        Index("ix_settlement_records_report_id", "report_id"),
        Index(
            "ix_settlement_records_biller_transaction_id",
            "biller_transaction_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    report_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("reconciliation_reports.id", ondelete="CASCADE"),
        nullable=False,
    )
    biller_code: Mapped[str] = mapped_column(String(32), nullable=False)
    biller_transaction_id: Mapped[str] = mapped_column(String(128), nullable=False)
    reference: Mapped[str] = mapped_column(String(64), nullable=False)
    amount: Mapped[Money] = mapped_column(MoneyType(), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    settlement_date: Mapped[date] = mapped_column(Date, nullable=False)


class ReconciliationDifferenceRecord(Base):
    __tablename__ = "reconciliation_differences"
    __table_args__ = (Index("ix_reconciliation_differences_report_id", "report_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    report_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("reconciliation_reports.id", ondelete="CASCADE"),
        nullable=False,
    )
    payment_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    biller_transaction_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    difference_type: Mapped[str] = mapped_column(String(64), nullable=False)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
