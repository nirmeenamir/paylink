from __future__ import annotations

from collections.abc import Mapping
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from ..schema import (
    AgentPaymentCreateRequest,
    BillInquiryResponse,
    PaymentCreateRequest,
    PaymentResponse,
)


async def inquire_bill(
    db: AsyncSession,
    token: str,
    biller_code: str,
    service_id: UUID,
    fields: Mapping[str, str],
) -> BillInquiryResponse:
    raise NotImplementedError


async def create_payment(
    db: AsyncSession,
    token: str,
    data: PaymentCreateRequest,
) -> PaymentResponse:
    raise NotImplementedError


async def create_agent_payment(
    db: AsyncSession,
    token: str,
    data: AgentPaymentCreateRequest,
) -> PaymentResponse:
    raise NotImplementedError


__all__ = ["create_agent_payment", "create_payment", "inquire_bill"]
