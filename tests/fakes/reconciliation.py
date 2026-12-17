from __future__ import annotations

from datetime import date
from uuid import UUID

from src.reconciliation.domain import (
    PaymentSnapshot,
    ReconciliationReport,
    SettlementLine,
)


class InMemoryPaymentDirectory:
    def __init__(self, payments: list[PaymentSnapshot]) -> None:
        self.payments = payments

    async def find_by_biller_transaction_id(
        self,
        biller_code: str,
        biller_transaction_id: str,
    ) -> PaymentSnapshot | None:
        return next(
            (
                payment
                for payment in self.payments
                if payment.biller_code == biller_code
                and payment.biller_transaction_id == biller_transaction_id
            ),
            None,
        )

    async def find_by_reference(self, reference: str) -> PaymentSnapshot | None:
        return next(
            (payment for payment in self.payments if payment.reference == reference),
            None,
        )

    async def list_for_day(
        self,
        biller_code: str,
        day: date,
    ) -> list[PaymentSnapshot]:
        return [payment for payment in self.payments if payment.biller_code == biller_code]


class RecordingResolver:
    def __init__(self) -> None:
        self.confirm_calls: list[tuple[UUID, str]] = []
        self.fail_calls: list[tuple[UUID, str]] = []

    async def confirm_unknown(
        self,
        payment_id: UUID,
        biller_transaction_id: str,
    ) -> None:
        self.confirm_calls.append((payment_id, biller_transaction_id))

    async def fail_unknown(self, payment_id: UUID, reason: str) -> None:
        self.fail_calls.append((payment_id, reason))


class InMemoryReconciliationRepository:
    def __init__(self) -> None:
        self.reports: list[ReconciliationReport] = []
        self.saved: list[
            tuple[ReconciliationReport, list[SettlementLine], date]
        ] = []

    async def save(
        self,
        report: ReconciliationReport,
        lines: list[SettlementLine],
        settlement_date: date,
    ) -> None:
        self.reports.append(report)
        self.saved.append((report, list(lines), settlement_date))
