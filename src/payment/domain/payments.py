from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from src.shared.money import Money

from .enums import PaymentStatus
from .payment_state import (
    CompletedState,
    FailedState,
    FundsHeldState,
    InitiatedState,
    PaymentState,
    RefundedState,
    RejectedState,
    SentToBillerState,
    UnknownState,
)

_STATE_CLASSES: dict[PaymentStatus, type[PaymentState]] = {
    PaymentStatus.INITIATED: InitiatedState,
    PaymentStatus.FUNDS_HELD: FundsHeldState,
    PaymentStatus.SENT_TO_BILLER: SentToBillerState,
    PaymentStatus.COMPLETED: CompletedState,
    PaymentStatus.FAILED: FailedState,
    PaymentStatus.UNKNOWN: UnknownState,
    PaymentStatus.REJECTED: RejectedState,
    PaymentStatus.REFUNDED: RefundedState,
}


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
        if self.state is not PaymentStatus.INITIATED:
            raise ValueError(
                f"cannot initiate payment from {self.state.value}"
            )
        return self

    def hold_funds(self) -> None:
        self.transition("on_fraud_passed")

    def send_to_biller(self) -> None:
        self.transition("on_request_sent")

    def confirm(self) -> None:
        self.transition("on_biller_confirmed")

    def refuse(self, reason: str) -> None:
        self.transition("on_biller_refused")
        self.failure_reason = reason

    def mark_unknown(self) -> None:
        self.transition("on_timeout")

    def reconcile_outcome(self) -> None:
        raise NotImplementedError

    def transition(self, event: str) -> None:
        current_state = _STATE_CLASSES[self.state](self)
        handler = getattr(current_state, event, None)
        if not event.startswith("on_") or not callable(handler):
            raise ValueError(f"unknown payment event: {event!r}")
        next_state = handler()
        self.state = next_state.status


__all__ = ["Payment"]
