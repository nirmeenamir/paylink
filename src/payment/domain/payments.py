from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from src.shared.money import Money

from .enums import PaymentStatus


@dataclass(slots=True)
class Payment:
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

    def initiate(self) -> Payment:
        raise NotImplementedError

    def hold_funds(self) -> None:
        raise NotImplementedError

    def send_to_biller(self) -> None:
        raise NotImplementedError

    def confirm(self) -> None:
        raise NotImplementedError

    def refuse(self, reason: str) -> None:
        raise NotImplementedError

    def mark_unknown(self) -> None:
        raise NotImplementedError

    def reconcile_outcome(self) -> None:
        raise NotImplementedError

    def transition(self, event: str) -> None:
        raise NotImplementedError


__all__ = ["Payment"]
