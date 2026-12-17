from __future__ import annotations

from collections.abc import Mapping
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.clock import Clock
from src.fees import FeeService
from src.fraud import FraudChain
from src.shared.audit import AuditLogService
from src.shared.events import EventPublisher

from ..ports.biller import BillerAdapterProvider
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
    *,
    biller_provider: BillerAdapterProvider,
    clock: Clock | None = None,
    fee_service: FeeService | None = None,
) -> BillInquiryResponse:
    raise NotImplementedError


async def create_payment(
    db: AsyncSession,
    token: str,
    data: PaymentCreateRequest,
    *,
    biller_provider: BillerAdapterProvider,
    publisher: EventPublisher,
    clock: Clock | None = None,
    fee_service: FeeService | None = None,
    fraud_chain: FraudChain | None = None,
    audit_log: AuditLogService | None = None,
) -> PaymentResponse:
    raise NotImplementedError


async def create_agent_payment(
    db: AsyncSession,
    token: str,
    data: AgentPaymentCreateRequest,
    *,
    biller_provider: BillerAdapterProvider,
    publisher: EventPublisher,
    clock: Clock | None = None,
    fee_service: FeeService | None = None,
    fraud_chain: FraudChain | None = None,
    audit_log: AuditLogService | None = None,
) -> PaymentResponse:
    raise NotImplementedError


__all__ = ["create_agent_payment", "create_payment", "inquire_bill"]
