from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from src.shared.errors import AppError
from src.shared.money import Money


class BillerUnavailableError(AppError):
    """Raised by inquire_bill when the biller does not answer or answers
    something unreadable. Payment calls never raise it: they return a
    BillerResult (TIMEOUT, REFUSED, ...) instead."""
    status_code = 503
    code = "BILLER_UNAVAILABLE"
    message = "The biller is not available right now. Please try again later."

class BillerNotSupportedError(AppError):
    """Raised when the catalog knows a biller but no adapter is registered
    for its code."""
    status_code = 422
    code = "BILLER_NOT_SUPPORTED"
    message = "This biller is not supported yet."


class BillerOutcome(StrEnum):
    CONFIRMED = "CONFIRMED"
    REFUSED = "REFUSED"
    PENDING = "PENDING"
    TIMEOUT = "TIMEOUT"
    NOT_FOUND = "NOT_FOUND"

@dataclass(frozen=True, slots=True)
class BillInquiryResult:
    bill_amount: Money
    bill_reference: str
    customer_name: str | None = None

@dataclass(frozen=True, slots=True)
class BillerPaymentRequest:
    reference: str
    fields: Mapping[str, str]
    bill_reference: str | None
    amount: Money

@dataclass(frozen=True, slots=True)
class BillerResult:
    outcome: BillerOutcome
    biller_transaction_id: str | None = None
    error_code: str | None = None

@dataclass(frozen=True, slots=True)
class BillerCallback:
    reference: str
    outcome: BillerOutcome
    biller_transaction_id: str | None = None
    error_code: str | None = None

class BillerAdapter(Protocol):
    code: str
    async def inquire_bill(self, fields: Mapping[str, str]) -> BillInquiryResult: ...
    async def send_payment(self, request: BillerPaymentRequest) -> BillerResult: ...
    async def query_payment(self, reference: str) -> BillerResult: ...
    def parse_callback(self, payload: Mapping[str, Any]) -> BillerCallback: ...

@runtime_checkable
class BillerAdapterProvider(Protocol):
    """How Payment gets the adapter of a biller, by its code. Payment owns this
    port and never imports a concrete adapter or the factory."""

    def get(self, code: str) -> BillerAdapter: ...
