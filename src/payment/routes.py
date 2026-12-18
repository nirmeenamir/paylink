from __future__ import annotations

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from src.identity.dependency import CurrentAdmin, CurrentUser, SessionDB

from .dependencies import BillerProviderDep, EventPublisherDep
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
from .services import initiation, processing, refund, reporting

payment_router = APIRouter(prefix="/api", tags=["payments"])


@payment_router.post("/billers/{biller_code}/services/{service_id}/inquiry")
async def inquire_bill(
    biller_code: str,
    service_id: UUID,
    data: BillInquiryRequest,
    token: CurrentUser,
    db: SessionDB,
    biller_provider: BillerProviderDep,
) -> BillInquiryResponse:
    return await initiation.inquire_bill(
        db,
        token,
        biller_code,
        service_id,
        data.fields,
        biller_provider=biller_provider,
    )


@payment_router.post("/payments")
async def create_payment(
    data: PaymentCreateRequest,
    token: CurrentUser,
    db: SessionDB,
    biller_provider: BillerProviderDep,
    publisher: EventPublisherDep,
) -> PaymentResponse:
    return await initiation.create_payment(
        db,
        token,
        data,
        biller_provider=biller_provider,
        publisher=publisher,
    )


@payment_router.post("/agents/payments")
async def create_agent_payment(
    data: AgentPaymentCreateRequest,
    token: CurrentUser,
    db: SessionDB,
    biller_provider: BillerProviderDep,
    publisher: EventPublisherDep,
) -> PaymentResponse:
    return await initiation.create_agent_payment(
        db,
        token,
        data,
        biller_provider=biller_provider,
        publisher=publisher,
    )


@payment_router.get("/payments/{payment_id}")
async def get_payment(
    payment_id: UUID,
    token: CurrentUser,
    db: SessionDB,
) -> PaymentResponse:
    return await processing.get_payment(db, token, payment_id)


@payment_router.post("/payments/{payment_id}/refunds")
async def request_refund(
    payment_id: UUID,
    data: RefundCreateRequest,
    token: CurrentUser,
    db: SessionDB,
) -> RefundRequestResponse:
    return await refund.request_refund(db, token, payment_id, data)


@payment_router.get("/support/payments/{reference}")
async def search_payment(
    reference: str,
    token: CurrentUser,
    db: SessionDB,
) -> PaymentDetailResponse:
    return await processing.search_payment(db, token, reference)


@payment_router.get("/support/refunds")
async def list_refunds(
    token: CurrentUser,
    db: SessionDB,
    status: RefundRequestStatus | None = None,
) -> list[RefundRequestResponse]:
    return await refund.list_refunds(db, token, status)


@payment_router.post("/support/refunds/{refund_id}/approve")
async def approve_refund(
    refund_id: UUID,
    data: RefundDecisionRequest,
    token: CurrentUser,
    db: SessionDB,
    publisher: EventPublisherDep,
) -> RefundRequestResponse:
    return await refund.approve_refund(
        db,
        token,
        refund_id,
        data,
        publisher=publisher,
    )


@payment_router.post("/support/refunds/{refund_id}/reject")
async def reject_refund(
    refund_id: UUID,
    data: RefundDecisionRequest,
    token: CurrentUser,
    db: SessionDB,
    publisher: EventPublisherDep,
) -> RefundRequestResponse:
    return await refund.reject_refund(
        db,
        token,
        refund_id,
        data,
        publisher=publisher,
    )


@payment_router.get("/admin/payments/daily-totals")
async def get_daily_totals(
    admin_id: CurrentAdmin,
    db: SessionDB,
    report_date: Annotated[date, Query(alias="date")],
) -> DailyTotalsResponse:
    return await reporting.get_daily_totals(db, report_date)


__all__ = ["payment_router"]
