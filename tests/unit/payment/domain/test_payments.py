from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from src.payment.domain.enums import PaymentStatus
from src.payment.domain.payments import Payment
from src.shared.money import Money

pytestmark = pytest.mark.unit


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


def test_initiate_starts_the_payment_and_returns_it():
    payment = make_payment()

    result = payment.initiate()

    assert result is payment
    assert payment.state is PaymentStatus.INITIATED


def test_hold_funds_moves_initiated_to_funds_held():
    payment = make_payment(PaymentStatus.INITIATED)

    payment.hold_funds()

    assert payment.state is PaymentStatus.FUNDS_HELD


def test_hold_funds_is_rejected_from_another_state():
    payment = make_payment(PaymentStatus.FUNDS_HELD)

    with pytest.raises(Exception) as exc:
        payment.hold_funds()

    assert not isinstance(exc.value, NotImplementedError)


def test_send_to_biller_moves_funds_held_to_sent_to_biller():
    payment = make_payment(PaymentStatus.FUNDS_HELD)

    payment.send_to_biller()

    assert payment.state is PaymentStatus.SENT_TO_BILLER


def test_send_to_biller_is_rejected_from_initiated():
    payment = make_payment(PaymentStatus.INITIATED)

    with pytest.raises(Exception) as exc:
        payment.send_to_biller()

    assert not isinstance(exc.value, NotImplementedError)


def test_confirm_completes_a_sent_payment():
    payment = make_payment(PaymentStatus.SENT_TO_BILLER)

    payment.confirm()

    assert payment.state is PaymentStatus.COMPLETED


def test_refuse_fails_a_sent_payment_and_records_the_reason():
    payment = make_payment(PaymentStatus.SENT_TO_BILLER)

    payment.refuse("BILLER_REFUSED")

    assert payment.state is PaymentStatus.FAILED
    assert payment.failure_reason == "BILLER_REFUSED"


def test_mark_unknown_marks_a_sent_payment_unknown():
    payment = make_payment(PaymentStatus.SENT_TO_BILLER)

    payment.mark_unknown()

    assert payment.state is PaymentStatus.UNKNOWN


def test_transition_applies_a_named_event():
    payment = make_payment(PaymentStatus.INITIATED)

    payment.transition("on_fraud_passed")

    assert payment.state is PaymentStatus.FUNDS_HELD


def test_transition_rejects_an_unknown_event():
    payment = make_payment(PaymentStatus.INITIATED)

    with pytest.raises(Exception) as exc:
        payment.transition("not_a_real_event")

    assert not isinstance(exc.value, NotImplementedError)
