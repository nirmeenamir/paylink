from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.money import Money

from .models import (
    IdempotencyRecord,
    Payment,
    PaymentStatus,
    PaymentStatusHistory,
    RefundRequestModel,
    RefundRequestStatus,
)

_PAID_STATES = (
    PaymentStatus.FUNDS_HELD,
    PaymentStatus.SENT_TO_BILLER,
    PaymentStatus.UNKNOWN,
    PaymentStatus.COMPLETED,
)


def _as_uuid(user_id: UUID | str) -> UUID:
    try:
        return user_id if isinstance(user_id, UUID) else UUID(str(user_id))
    except ValueError as exc:
        raise ValueError(f"user_id must be a UUID, got {user_id!r}") from exc


def _as_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


async def create_payment(db: AsyncSession, payment: Payment) -> Payment:
    db.add(payment)
    await db.flush()
    return payment


async def get_payment_by_id(
    db: AsyncSession, payment_id: UUID
) -> Payment | None:
    return await db.scalar(select(Payment).where(Payment.id == payment_id))


async def get_payment_by_reference(
    db: AsyncSession, reference: str
) -> Payment | None:
    return await db.scalar(select(Payment).where(Payment.reference == reference))


async def get_payment_for_update(
    db: AsyncSession, payment_id: UUID
) -> Payment | None:
    return await db.scalar(
        select(Payment).where(Payment.id == payment_id).with_for_update()
    )


async def save_payment(db: AsyncSession, payment: Payment) -> Payment:
    db.add(payment)
    await db.flush()
    return payment


async def total_paid_on(
    db: AsyncSession, user_id: UUID | str, day: date
) -> Money:
    start, end = _day_bounds(day)
    total = await db.scalar(
        select(func.sum(Payment.amount)).where(
            Payment.customer_id == _as_uuid(user_id),
            Payment.created_at >= start,
            Payment.created_at < end,
            Payment.state.in_(_PAID_STATES),
        )
    )
    return Money.zero() if total is None else Money(total)


def _day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=UTC)
    return start, start + timedelta(days=1)


async def completed_payment_summaries_on(
    db: AsyncSession, day: date
) -> list[tuple[UUID, Money, Money]]:
    start, end = _day_bounds(day)
    result = await db.execute(
        select(Payment.id, Payment.amount, Payment.fee_amount)
        .where(
            Payment.created_at >= start,
            Payment.created_at < end,
            Payment.state == PaymentStatus.COMPLETED,
        )
        .order_by(Payment.created_at.asc(), Payment.id.asc())
    )
    return [
        (payment_id, Money(amount), Money(fee_amount))
        for payment_id, amount, fee_amount in result.all()
    ]


async def failed_payment_service_ids_on(
    db: AsyncSession, day: date
) -> list[UUID]:
    start, end = _day_bounds(day)
    result = await db.scalars(
        select(Payment.service_id).where(
            Payment.created_at >= start,
            Payment.created_at < end,
            Payment.state.in_((PaymentStatus.FAILED, PaymentStatus.REFUNDED)),
        )
    )
    return list(result.all())


async def count_since(
    db: AsyncSession, user_id: UUID | str, since: datetime
) -> int:
    count = await db.scalar(
        select(func.count())
        .select_from(Payment)
        .where(
            Payment.customer_id == _as_uuid(user_id),
            Payment.created_at >= _as_utc(since),
            Payment.state != PaymentStatus.INITIATED,
        )
    )
    return int(count or 0)


async def add_status_history(
    db: AsyncSession, history: PaymentStatusHistory
) -> PaymentStatusHistory:
    db.add(history)
    await db.flush()
    return history


async def get_status_history(
    db: AsyncSession, payment_id: UUID
) -> list[PaymentStatusHistory]:
    result = await db.scalars(
        select(PaymentStatusHistory)
        .where(PaymentStatusHistory.payment_id == payment_id)
        .order_by(
            PaymentStatusHistory.created_at.asc(),
            PaymentStatusHistory.id.asc(),
        )
    )
    return list(result.all())


async def get_idempotency_record_by_key(
    db: AsyncSession, idempotency_key: str
) -> IdempotencyRecord | None:
    return await db.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.idempotency_key == idempotency_key
        )
    )


async def get_idempotency_record_by_payment_id(
    db: AsyncSession, payment_id: UUID
) -> IdempotencyRecord | None:
    return await db.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.payment_id == payment_id
        )
    )


async def create_idempotency_record(
    db: AsyncSession, record: IdempotencyRecord
) -> IdempotencyRecord:
    db.add(record)
    await db.flush()
    return record


async def update_idempotency_record(
    db: AsyncSession,
    record: IdempotencyRecord,
    response_snapshot: dict[str, Any],
) -> IdempotencyRecord:
    record.response_snapshot = response_snapshot
    db.add(record)
    await db.flush()
    return record


async def create_refund_request(
    db: AsyncSession, refund: RefundRequestModel
) -> RefundRequestModel:
    db.add(refund)
    await db.flush()
    return refund


async def get_refund_request_by_id(
    db: AsyncSession, refund_id: UUID
) -> RefundRequestModel | None:
    return await db.scalar(
        select(RefundRequestModel).where(RefundRequestModel.id == refund_id)
    )


async def get_refund_request_for_update(
    db: AsyncSession, refund_id: UUID
) -> RefundRequestModel | None:
    return await db.scalar(
        select(RefundRequestModel)
        .where(RefundRequestModel.id == refund_id)
        .with_for_update()
    )


async def save_refund_request(
    db: AsyncSession, refund: RefundRequestModel
) -> RefundRequestModel:
    db.add(refund)
    await db.flush()
    return refund


async def list_refund_requests(
    db: AsyncSession, status: RefundRequestStatus | None = None
) -> list[RefundRequestModel]:
    query = select(RefundRequestModel)
    if status is not None:
        query = query.where(RefundRequestModel.status == status)
    result = await db.scalars(
        query.order_by(
            RefundRequestModel.requested_at.desc(),
            RefundRequestModel.id.desc(),
        )
    )
    return list(result.all())


async def get_blocking_refund_request_for_payment(
    db: AsyncSession, payment_id: UUID
) -> RefundRequestModel | None:
    return await db.scalar(
        select(RefundRequestModel)
        .where(
            RefundRequestModel.payment_id == payment_id,
            RefundRequestModel.status.in_(
                (
                    RefundRequestStatus.PENDING,
                    RefundRequestStatus.APPROVED,
                )
            ),
        )
        .limit(1)
    )


__all__ = [
    "create_payment",
    "get_payment_by_id",
    "get_payment_by_reference",
    "get_payment_for_update",
    "save_payment",
    "total_paid_on",
    "completed_payment_summaries_on",
    "failed_payment_service_ids_on",
    "count_since",
    "add_status_history",
    "get_status_history",
    "get_idempotency_record_by_key",
    "get_idempotency_record_by_payment_id",
    "create_idempotency_record",
    "update_idempotency_record",
    "create_refund_request",
    "get_refund_request_by_id",
    "get_refund_request_for_update",
    "save_refund_request",
    "list_refund_requests",
    "get_blocking_refund_request_for_payment",
]
