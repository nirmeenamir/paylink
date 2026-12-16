"""Fraud's view of payment history, backed by the Payment module.

Fraud owns no tables (ADR-003), so it asks Payment through Payment's public
functions: ``total_paid_on`` and ``count_since``.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from src.payment import count_since, total_paid_on
from src.shared.money import Money


class SqlPaymentHistory:
    """Implements the ``PaymentHistory`` port of the fraud rules."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def total_paid_on(self, user_id: str, day: date) -> Money:
        return await total_paid_on(self._session, user_id, day)

    async def count_since(self, user_id: str, since: datetime) -> int:
        return await count_since(self._session, user_id, since)


__all__ = ["SqlPaymentHistory"]
