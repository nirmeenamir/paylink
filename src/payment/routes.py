from __future__ import annotations

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from src.identity.dependency import CurrentAdmin, CurrentUser, SessionDB

from .schema import (
    AgentPaymentCreateRequest,
    BillInquiryRequest,
    BillInquiryResponse,
    DailyTotalsResponse,
    PaymentCreateRequest,
    PaymentDetailResponse,
    PaymentResponse,
    RefundCreateRequest,
    RefundDecisionRequest,
    RefundRequestResponse,
    RefundRequestStatus,
)

payment_router = APIRouter(prefix="/api", tags=["payments"])


@payment_router.post("/billers/{biller_code}/services/{service_id}/inquiry")
async def inquire_bill(
    biller_code: str,
    service_id: UUID,
    data: BillInquiryRequest,
    token: CurrentUser,
    db: SessionDB,
) -> BillInquiryResponse:
    raise NotImplementedError


@payment_router.post("/payments")
async def create_payment(
    data: PaymentCreateRequest,
    token: CurrentUser,
    db: SessionDB,
) -> PaymentResponse:
    raise NotImplementedError


@payment_router.post("/agents/payments")
async def create_agent_payment(
    data: AgentPaymentCreateRequest,
    token: CurrentUser,
    db: SessionDB,
) -> PaymentResponse:
    raise NotImplementedError


@payment_router.get("/payments/{payment_id}")
async def get_payment(
    payment_id: UUID,
    token: CurrentUser,
    db: SessionDB,
) -> PaymentResponse:
    raise NotImplementedError


@payment_router.post("/payments/{payment_id}/refunds")
async def request_refund(
    payment_id: UUID,
    data: RefundCreateRequest,
    token: CurrentUser,
    db: SessionDB,
) -> RefundRequestResponse:
    raise NotImplementedError


@payment_router.get("/support/payments/{reference}")
async def search_payment(
    reference: str,
    token: CurrentUser,
    db: SessionDB,
) -> PaymentDetailResponse:
    raise NotImplementedError


@payment_router.get("/support/refunds")
async def list_refunds(
    token: CurrentUser,
    db: SessionDB,
    status: RefundRequestStatus | None = None,
) -> list[RefundRequestResponse]:
    raise NotImplementedError


@payment_router.post("/support/refunds/{refund_id}/approve")
async def approve_refund(
    refund_id: UUID,
    data: RefundDecisionRequest,
    token: CurrentUser,
    db: SessionDB,
) -> RefundRequestResponse:
    raise NotImplementedError


@payment_router.post("/support/refunds/{refund_id}/reject")
async def reject_refund(
    refund_id: UUID,
    data: RefundDecisionRequest,
    token: CurrentUser,
    db: SessionDB,
) -> RefundRequestResponse:
    raise NotImplementedError


@payment_router.get("/admin/payments/daily-totals")
async def get_daily_totals(
    admin_id: CurrentAdmin,
    db: SessionDB,
    report_date: Annotated[date, Query(alias="date")],
) -> DailyTotalsResponse:
    raise NotImplementedError


__all__ = ["payment_router"]
