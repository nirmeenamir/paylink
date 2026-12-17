from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from src.shared.money import Money

from .models import PaymentStatus

NonBlank128 = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=128),
]
NonBlank255 = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
]


class BillInquiryRequest(BaseModel):
    fields: dict[str, str]


class BillInquiryResponse(BaseModel):
    service_id: UUID
    biller_code: str
    bill_reference: str
    customer_name: str | None
    bill_amount: Money
    fee_amount: Money
    total_amount: Money


class PaymentCreateRequest(BaseModel):
    idempotency_key: NonBlank128
    service_id: UUID
    bill_reference: NonBlank128
    fields: dict[str, str]
    amount: Money

    @field_validator("amount")
    @classmethod
    def amount_must_be_positive(cls, value: Money) -> Money:
        if value <= Money.zero():
            raise ValueError("amount must be positive")
        return value


class AgentPaymentCreateRequest(PaymentCreateRequest):
    customer_id: UUID


class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    reference: str
    idempotency_key: str
    customer_id: UUID
    agent_id: UUID | None
    service_id: UUID
    bill_reference: str
    amount: Money
    fee_amount: Money
    total_amount: Money
    state: PaymentStatus
    biller_transaction_id: str | None
    failure_reason: str | None
    created_at: datetime
    updated_at: datetime


class PaymentStatusHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    from_state: PaymentStatus
    to_state: PaymentStatus
    event: str
    created_at: datetime


class PaymentLedgerEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    wallet_id: UUID
    payment_id: UUID | None
    entry_type: str
    bucket: str
    amount: Money
    description: str | None
    created_at: datetime


class PaymentDetailResponse(PaymentResponse):
    status_history: list[PaymentStatusHistoryResponse]
    ledger_entries: list[PaymentLedgerEntryResponse]


class RefundRequestStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class RefundCreateRequest(BaseModel):
    reason: NonBlank255


class RefundDecisionRequest(BaseModel):
    reason: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=255),
    ] | None = None


class RefundRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    payment_id: UUID
    payment_reference: str
    customer_id: UUID
    amount: Money
    reason: str
    status: RefundRequestStatus
    requested_at: datetime
    reviewed_at: datetime | None
    reviewer_id: UUID | None
    decision_reason: str | None
    refund_ledger_entry_id: UUID | None


class BillerFailureCount(BaseModel):
    biller_code: str
    failure_count: int = Field(ge=0)


class DailyTotalsResponse(BaseModel):
    report_date: date
    payments_count: int = Field(ge=0)
    payments_total: Money
    fees_earned: Money
    commissions_paid: Money
    failures_by_biller: list[BillerFailureCount]
