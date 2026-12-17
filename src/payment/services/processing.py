from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.clock import Clock
from src.fees import FeeService
from src.shared.audit import AuditLogService
from src.shared.events import EventPublisher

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
    *,
    publisher: EventPublisher,
    clock: Clock | None = None,
    fee_service: FeeService | None = None,
    audit_log: AuditLogService | None = None,
) -> PaymentResponse:
    raise NotImplementedError


__all__ = ["apply_biller_result", "get_payment"]
