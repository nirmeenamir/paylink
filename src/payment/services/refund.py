from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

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
) -> RefundRequestResponse:
    raise NotImplementedError


async def reject_refund(
    db: AsyncSession,
    token: str,
    refund_id: UUID,
    data: RefundDecisionRequest,
) -> RefundRequestResponse:
    raise NotImplementedError


async def release_failed_payment(
    db: AsyncSession,
    payment_id: UUID,
) -> PaymentResponse:
    raise NotImplementedError


__all__ = [
    "approve_refund",
    "list_refunds",
    "reject_refund",
    "release_failed_payment",
    "request_refund",
]
