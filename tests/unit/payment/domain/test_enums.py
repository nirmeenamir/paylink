from __future__ import annotations

import pytest

from src.payment.domain.enums import PaymentStatus

pytestmark = pytest.mark.unit


def test_payment_status_values_match_the_state_machine():
    assert [status.value for status in PaymentStatus] == [
        "INITIATED",
        "FUNDS_HELD",
        "SENT_TO_BILLER",
        "COMPLETED",
        "FAILED",
        "UNKNOWN",
        "REJECTED",
        "REFUNDED",
    ]


def test_payment_status_is_a_string_enum():
    assert PaymentStatus.INITIATED == "INITIATED"
    assert str(PaymentStatus.UNKNOWN) == "UNKNOWN"
