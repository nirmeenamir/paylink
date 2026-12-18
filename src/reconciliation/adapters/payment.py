from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.biller_catalog.models import BillerModel, BillerServiceModel
from src.payment.models import Payment, PaymentStatus, PaymentStatusHistory
from src.payment.ports.biller import BillerOutcome, BillerResult
from src.payment.services.processing import apply_biller_result
from src.reconciliation.domain import PaymentSnapshot
from src.reconciliation.repository import SqlReconciliationRepository
from src.reconciliation.service import ReconciliationService
from src.shared.events import EventPublisher


def _snapshot(payment: Payment, biller_code: str) -> PaymentSnapshot:
    return PaymentSnapshot(
        payment_id=payment.id,
        reference=payment.reference,
        biller_code=biller_code,
        biller_transaction_id=payment.biller_transaction_id,
        amount=payment.amount.amount,
        state=payment.state.value,
    )


class SqlPaymentDirectory:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_biller_transaction_id(
        self,
        biller_code: str,
        biller_transaction_id: str,
    ) -> PaymentSnapshot | None:
        result = await self._session.execute(
            select(Payment, BillerModel.code)
            .join(BillerServiceModel, Payment.service_id == BillerServiceModel.id)
            .join(BillerModel, BillerServiceModel.biller_id == BillerModel.id)
            .where(
                BillerModel.code == biller_code,
                Payment.biller_transaction_id == biller_transaction_id,
            )
        )
        row = result.first()
        return None if row is None else _snapshot(row[0], row[1])

    async def find_by_reference(self, reference: str) -> PaymentSnapshot | None:
        result = await self._session.execute(
            select(Payment, BillerModel.code)
            .join(BillerServiceModel, Payment.service_id == BillerServiceModel.id)
            .join(BillerModel, BillerServiceModel.biller_id == BillerModel.id)
            .where(Payment.reference == reference)
        )
        row = result.first()
        return None if row is None else _snapshot(row[0], row[1])

    async def list_for_day(
        self,
        biller_code: str,
        day: date,
    ) -> list[PaymentSnapshot]:
        start = datetime.combine(day, time.min, tzinfo=UTC)
        end = start + timedelta(days=1)
        result = await self._session.execute(
            select(Payment, BillerModel.code)
            .join(BillerServiceModel, Payment.service_id == BillerServiceModel.id)
            .join(BillerModel, BillerServiceModel.biller_id == BillerModel.id)
            .where(
                BillerModel.code == biller_code,
                Payment.created_at >= start,
                Payment.created_at < end,
            )
        )
        return [_snapshot(payment, code) for payment, code in result.all()]


class SqlPaymentResolver:
    """Resolve UNKNOWN outcomes through Payment when an event publisher is supplied."""

    def __init__(
        self,
        session: AsyncSession,
        publisher: EventPublisher | None = None,
    ) -> None:
        self._session = session
        self._publisher = publisher

    async def confirm_unknown(
        self,
        payment_id: UUID,
        biller_transaction_id: str,
    ) -> None:
        payment = await self._session.scalar(
            select(Payment).where(Payment.id == payment_id).with_for_update()
        )
        if payment is None or payment.state != PaymentStatus.UNKNOWN:
            return

        if self._publisher is not None:
            await apply_biller_result(
                self._session,
                payment.reference,
                BillerResult(
                    outcome=BillerOutcome.CONFIRMED,
                    biller_transaction_id=biller_transaction_id,
                ),
                publisher=self._publisher,
            )
            return

        payment.state = PaymentStatus.COMPLETED
        payment.biller_transaction_id = biller_transaction_id
        self._session.add(
            PaymentStatusHistory(
                payment_id=payment.id,
                from_state=PaymentStatus.UNKNOWN,
                to_state=PaymentStatus.COMPLETED,
                event="reconciliation_confirmed",
            )
        )
        await self._session.flush()

    async def fail_unknown(self, payment_id: UUID, reason: str) -> None:
        if self._publisher is None:
            raise NotImplementedError(
                "Cannot fail an UNKNOWN payment without an event publisher; "
                "the Payment service releases held wallet funds safely."
            )
        payment = await self._session.scalar(
            select(Payment).where(Payment.id == payment_id)
        )
        if payment is None or payment.state != PaymentStatus.UNKNOWN:
            return
        await apply_biller_result(
            self._session,
            payment.reference,
            BillerResult(
                outcome=BillerOutcome.NOT_FOUND,
                error_code=reason,
            ),
            publisher=self._publisher,
        )


def build_reconciliation_service(
    session: AsyncSession,
    publisher: EventPublisher | None = None,
) -> ReconciliationService:
    return ReconciliationService(
        directory=SqlPaymentDirectory(session),
        resolver=SqlPaymentResolver(session, publisher=publisher),
        repository=SqlReconciliationRepository(session),
    )


__all__ = [
    "SqlPaymentDirectory",
    "SqlPaymentResolver",
    "build_reconciliation_service",
]
