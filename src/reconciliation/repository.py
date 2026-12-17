from __future__ import annotations

from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from src.reconciliation.domain import ReconciliationReport, SettlementLine
from src.reconciliation.models import (
    ReconciliationDifferenceRecord,
    ReconciliationReportRecord,
    SettlementRecord,
)
from src.shared.money import Money


class SqlReconciliationRepository:
    """Persists reconciliation rows; the caller owns the transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(
        self,
        report: ReconciliationReport,
        lines: list[SettlementLine],
        settlement_date: date,
    ) -> None:
        report_record = ReconciliationReportRecord(
            id=report.report_id,
            report_date=report.report_date,
            biller_code=report.biller_code,
            matched_count=report.matched_count,
            difference_count=report.difference_count,
        )
        self._session.add(report_record)
        await self._session.flush()

        self._session.add_all(
            [
                SettlementRecord(
                    report_id=report.report_id,
                    biller_code=line.biller_code,
                    biller_transaction_id=line.biller_transaction_id,
                    reference=line.reference,
                    amount=Money(line.amount),
                    status=line.status,
                    paid_at=line.paid_at,
                    settlement_date=settlement_date,
                )
                for line in lines
            ]
        )
        self._session.add_all(
            [
                ReconciliationDifferenceRecord(
                    report_id=report.report_id,
                    payment_id=difference.payment_id,
                    biller_transaction_id=difference.biller_transaction_id,
                    difference_type=difference.difference_type,
                    details=difference.details,
                )
                for difference in report.differences
            ]
        )
        await self._session.flush()


__all__ = ["SqlReconciliationRepository"]
