from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from ..ports.biller import BillerResult
from ..schema import PaymentResponse


async def get_payment(
    db: AsyncSession,
    token: str,
    payment_id: UUID,
) -> PaymentResponse:
    raise NotImplementedError


async def apply_biller_result(
    db: AsyncSession,
    reference: str,
    result: BillerResult,
) -> PaymentResponse:
    raise NotImplementedError


__all__ = ["apply_biller_result", "get_payment"]
