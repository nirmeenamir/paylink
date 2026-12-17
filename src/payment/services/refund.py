from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.clock import Clock
from src.shared.audit import AuditLogService
from src.shared.events import EventPublisher

from ..schema import (
    PaymentResponse,
    RefundCreateRequest,
    RefundDecisionRequest,
    RefundRequestResponse,
    RefundRequestStatus,
)


async def request_refund(
    db: AsyncSession,
    token: str,
    payment_id: UUID,
    data: RefundCreateRequest,
    *,
    audit_log: AuditLogService | None = None,
) -> RefundRequestResponse:
    raise NotImplementedError


async def list_refunds(
    db: AsyncSession,
    token: str,
    status: RefundRequestStatus | None = None,
) -> list[RefundRequestResponse]:
    raise NotImplementedError


async def approve_refund(
    db: AsyncSession,
    token: str,
    refund_id: UUID,
    data: RefundDecisionRequest,
    *,
    publisher: EventPublisher,
    clock: Clock | None = None,
    audit_log: AuditLogService | None = None,
) -> RefundRequestResponse:
    raise NotImplementedError


async def reject_refund(
    db: AsyncSession,
    token: str,
    refund_id: UUID,
    data: RefundDecisionRequest,
    *,
    publisher: EventPublisher,
    clock: Clock | None = None,
    audit_log: AuditLogService | None = None,
) -> RefundRequestResponse:
    raise NotImplementedError


async def release_failed_payment(
    db: AsyncSession,
    payment_id: UUID,
    *,
    publisher: EventPublisher,
    clock: Clock | None = None,
    audit_log: AuditLogService | None = None,
) -> PaymentResponse:
    raise NotImplementedError


__all__ = [
    "approve_refund",
    "list_refunds",
    "reject_refund",
    "release_failed_payment",
    "request_refund",
]
