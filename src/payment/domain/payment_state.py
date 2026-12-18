from __future__ import annotations

from abc import ABC
from typing import TYPE_CHECKING

from .enums import PaymentStatus

if TYPE_CHECKING:
    from .payments import Payment


class PaymentState(ABC):  # noqa: B024
    status: PaymentStatus

    def __init__(self, payment: Payment) -> None:
        self._payment = payment

    def _reject(self, event: str) -> PaymentState:
        raise ValueError(
            f"event {event!r} is not allowed from {type(self).__name__}"
        )

    def on_fraud_passed(self) -> PaymentState:
        return self._reject("on_fraud_passed")

    def on_fraud_failed(self) -> PaymentState:
        return self._reject("on_fraud_failed")

    def on_request_sent(self) -> PaymentState:
        return self._reject("on_request_sent")

    def on_biller_confirmed(self) -> PaymentState:
        return self._reject("on_biller_confirmed")

    def on_biller_refused(self) -> PaymentState:
        return self._reject("on_biller_refused")

    def on_timeout(self) -> PaymentState:
        return self._reject("on_timeout")

    def on_late_confirmation(self) -> PaymentState:
        return self._reject("on_late_confirmation")

    def on_late_refusal(self) -> PaymentState:
        return self._reject("on_late_refusal")

    def on_hold_released(self) -> PaymentState:
        return self._reject("on_hold_released")


class InitiatedState(PaymentState):
    status = PaymentStatus.INITIATED

    def on_fraud_passed(self) -> PaymentState:
        return FundsHeldState(self._payment)

    def on_fraud_failed(self) -> PaymentState:
        return RejectedState(self._payment)


class FundsHeldState(PaymentState):
    status = PaymentStatus.FUNDS_HELD

    def on_request_sent(self) -> PaymentState:
        return SentToBillerState(self._payment)


class SentToBillerState(PaymentState):
    status = PaymentStatus.SENT_TO_BILLER

    def on_biller_confirmed(self) -> PaymentState:
        return CompletedState(self._payment)

    def on_biller_refused(self) -> PaymentState:
        return FailedState(self._payment)

    def on_timeout(self) -> PaymentState:
        return UnknownState(self._payment)


class CompletedState(PaymentState):
    status = PaymentStatus.COMPLETED


class FailedState(PaymentState):
    status = PaymentStatus.FAILED

    def on_hold_released(self) -> PaymentState:
        return RefundedState(self._payment)


class UnknownState(PaymentState):
    status = PaymentStatus.UNKNOWN

    def on_late_confirmation(self) -> PaymentState:
        return CompletedState(self._payment)

    def on_late_refusal(self) -> PaymentState:
        return FailedState(self._payment)


class RejectedState(PaymentState):
    status = PaymentStatus.REJECTED


class RefundedState(PaymentState):
    status = PaymentStatus.REFUNDED


__all__ = [
    "CompletedState",
    "FailedState",
    "FundsHeldState",
    "InitiatedState",
    "PaymentState",
    "RefundedState",
    "RejectedState",
    "SentToBillerState",
    "UnknownState",
]
