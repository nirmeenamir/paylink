"""Payment history queries exposed to other modules (ADR-003).

Fraud reads daily totals and recent payment counts through these functions;
it never queries the ``payments`` table directly.
"""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.money import Money

from ..repository import count_since as _count_since
from ..repository import total_paid_on as _total_paid_on


async def total_paid_on(
    session: AsyncSession, user_id: UUID | str, day: date
) -> Money:
    return await _total_paid_on(session, user_id, day)


async def count_since(
    session: AsyncSession, user_id: UUID | str, since: datetime
) -> int:
    return await _count_since(session, user_id, since)


__all__ = ["count_since", "total_paid_on"]
