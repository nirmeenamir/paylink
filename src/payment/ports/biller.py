"""BillerAdapter port.

Owned by Payment Processing (ADR-001). Concrete adapters live in
src/biller_integration and implement this Protocol. Payment never imports them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from src.shared.money import Money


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
    outcome: BillerOutcome  # CONFIRMED or REFUSED
    biller_transaction_id: str | None = None
    error_code: str | None = None

class BillerAdapter(Protocol):
    code: str
    async def inquire_bill(self, fields: Mapping[str, str]) -> BillInquiryResult: ...
    async def send_payment(self, request: BillerPaymentRequest) -> BillerResult: ...
    async def query_payment(self, reference: str) -> BillerResult: ...
    def parse_callback(self, payload: Mapping[str, Any]) -> BillerCallback: ...
