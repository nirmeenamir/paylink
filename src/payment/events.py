from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from src.shared.events import DomainEvent
from src.shared.money import Money


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentEvent(DomainEvent):
    payment_id: UUID
    reference: str
    customer_id: UUID
    customer_phone: str
    customer_email: str | None = None
    biller_code: str
    amount: Money
    fee_amount: Money


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentCompleted(PaymentEvent):
    total: Money


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentFailed(PaymentEvent):
    total: Money
    failure_reason: str


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentUnknown(PaymentEvent):
    total: Money


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentRefunded(PaymentEvent):
    total: Money


__all__ = [
    "PaymentEvent",
    "PaymentCompleted",
    "PaymentFailed",
    "PaymentUnknown",
    "PaymentRefunded",
]
