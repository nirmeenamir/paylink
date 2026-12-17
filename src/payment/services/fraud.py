"""Payment history queries exposed to other modules (ADR-003).

Fraud reads daily totals and recent payment counts through these functions;
it never queries the ``payments`` table directly.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.money import Money

from ..models import Payment, PaymentStatus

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


async def total_paid_on(
    session: AsyncSession, user_id: UUID | str, day: date
) -> Money:
    start = datetime.combine(day, time.min, tzinfo=UTC)
    end = start + timedelta(days=1)
    total = await session.scalar(
        select(func.sum(Payment.amount)).where(
            Payment.customer_id == _as_uuid(user_id),
            Payment.created_at >= start,
            Payment.created_at < end,
            Payment.state.in_(_PAID_STATES),
        )
    )
    return Money.zero() if total is None else Money(total)


async def count_since(
    session: AsyncSession, user_id: UUID | str, since: datetime
) -> int:
    count = await session.scalar(
        select(func.count())
        .select_from(Payment)
        .where(
            Payment.customer_id == _as_uuid(user_id),
            Payment.created_at >= _as_utc(since),
            Payment.state != PaymentStatus.INITIATED,
        )
    )
    return int(count or 0)


__all__ = ["count_since", "total_paid_on"]
