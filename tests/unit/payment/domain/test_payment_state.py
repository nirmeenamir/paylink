from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from src.payment.domain.enums import PaymentStatus
from src.payment.domain.payment_state import (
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
from src.payment.domain.payments import Payment
from src.shared.money import Money

pytestmark = pytest.mark.unit

EVENTS = (
    "on_fraud_passed",
    "on_fraud_failed",
    "on_request_sent",
    "on_biller_confirmed",
    "on_biller_refused",
    "on_timeout",
    "on_late_confirmation",
    "on_late_refusal",
    "on_hold_released",
)

ALLOWED = [
    (InitiatedState, PaymentStatus.INITIATED, "on_fraud_passed", FundsHeldState),
    (InitiatedState, PaymentStatus.INITIATED, "on_fraud_failed", RejectedState),
    (FundsHeldState, PaymentStatus.FUNDS_HELD, "on_request_sent", SentToBillerState),
    (
        SentToBillerState,
        PaymentStatus.SENT_TO_BILLER,
        "on_biller_confirmed",
        CompletedState,
    ),
    (
        SentToBillerState,
        PaymentStatus.SENT_TO_BILLER,
        "on_biller_refused",
        FailedState,
    ),
    (SentToBillerState, PaymentStatus.SENT_TO_BILLER, "on_timeout", UnknownState),
    (FailedState, PaymentStatus.FAILED, "on_hold_released", RefundedState),
    (
        UnknownState,
        PaymentStatus.UNKNOWN,
        "on_late_confirmation",
        CompletedState,
    ),
    (UnknownState, PaymentStatus.UNKNOWN, "on_late_refusal", FailedState),
]

STATE_CASES = [
    (InitiatedState, PaymentStatus.INITIATED),
    (FundsHeldState, PaymentStatus.FUNDS_HELD),
    (SentToBillerState, PaymentStatus.SENT_TO_BILLER),
    (CompletedState, PaymentStatus.COMPLETED),
    (FailedState, PaymentStatus.FAILED),
    (UnknownState, PaymentStatus.UNKNOWN),
    (RejectedState, PaymentStatus.REJECTED),
    (RefundedState, PaymentStatus.REFUNDED),
]


def make_payment(state: PaymentStatus = PaymentStatus.INITIATED) -> Payment:
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    return Payment(
        id=uuid4(),
        reference="PL-20261216-000001",
        idempotency_key="idem-1",
        customer_id=uuid4(),
        agent_id=None,
        service_id=uuid4(),
        bill_reference="BILL-1",
        amount=Money("350.00"),
        fee_amount=Money("2.50"),
        total_amount=Money("352.50"),
        state=state,
        biller_transaction_id=None,
        failure_reason=None,
        created_at=now,
        updated_at=now,
    )


@pytest.mark.parametrize(
    ("state_cls", "status", "event", "next_state_cls"), ALLOWED
)
def test_allowed_event_returns_the_next_state(
    state_cls: type[PaymentState],
    status: PaymentStatus,
    event: str,
    next_state_cls: type[PaymentState],
):
    state = state_cls(make_payment(status))

    result = getattr(state, event)()

    assert isinstance(result, next_state_cls)


@pytest.mark.parametrize(("state_cls", "status"), STATE_CASES)
def test_disallowed_events_raise_a_domain_error(
    state_cls: type[PaymentState], status: PaymentStatus
):
    allowed = {
        event
        for candidate_cls, _, event, _ in ALLOWED
        if candidate_cls is state_cls
    }
    state = state_cls(make_payment(status))

    for event in EVENTS:
        if event in allowed:
            continue
        with pytest.raises(Exception) as exc:
            getattr(state, event)()
        assert not isinstance(exc.value, NotImplementedError)
