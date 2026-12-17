from __future__ import annotations

from abc import ABC

from .payments import Payment


class PaymentState(ABC):  # noqa: B024
    def __init__(self, payment: Payment) -> None:
        self._payment = payment

    def on_fraud_passed(self) -> PaymentState:
        raise NotImplementedError

    def on_fraud_failed(self) -> PaymentState:
        raise NotImplementedError

    def on_request_sent(self) -> PaymentState:
        raise NotImplementedError

    def on_biller_confirmed(self) -> PaymentState:
        raise NotImplementedError

    def on_biller_refused(self) -> PaymentState:
        raise NotImplementedError

    def on_timeout(self) -> PaymentState:
        raise NotImplementedError

    def on_late_confirmation(self) -> PaymentState:
        raise NotImplementedError

    def on_late_refusal(self) -> PaymentState:
        raise NotImplementedError

    def on_hold_released(self) -> PaymentState:
        raise NotImplementedError


class InitiatedState(PaymentState):
    def on_fraud_passed(self) -> PaymentState:
        raise NotImplementedError

    def on_fraud_failed(self) -> PaymentState:
        raise NotImplementedError


class FundsHeldState(PaymentState):
    def on_request_sent(self) -> PaymentState:
        raise NotImplementedError


class SentToBillerState(PaymentState):
    def on_biller_confirmed(self) -> PaymentState:
        raise NotImplementedError

    def on_biller_refused(self) -> PaymentState:
        raise NotImplementedError

    def on_timeout(self) -> PaymentState:
        raise NotImplementedError


class CompletedState(PaymentState):
    pass


class FailedState(PaymentState):
    def on_hold_released(self) -> PaymentState:
        raise NotImplementedError


class UnknownState(PaymentState):
    def on_late_confirmation(self) -> PaymentState:
        raise NotImplementedError

    def on_late_refusal(self) -> PaymentState:
        raise NotImplementedError


class RejectedState(PaymentState):
    pass


class RefundedState(PaymentState):
    pass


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
