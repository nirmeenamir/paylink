from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from src.payment.domain.enums import PaymentStatus
from src.payment.domain.history import PaymentStatusHistory

pytestmark = pytest.mark.unit


def test_payment_status_history_carries_the_transition_details():
    history_id = uuid4()
    payment_id = uuid4()
    created_at = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)

    history = PaymentStatusHistory(
        id=history_id,
        payment_id=payment_id,
        from_state=PaymentStatus.INITIATED,
        to_state=PaymentStatus.FUNDS_HELD,
        event="fraud_passed",
        created_at=created_at,
    )

    assert history.id == history_id
    assert history.payment_id == payment_id
    assert history.from_state is PaymentStatus.INITIATED
    assert history.to_state is PaymentStatus.FUNDS_HELD
    assert history.event == "fraud_passed"
    assert history.created_at == created_at


def test_payment_status_history_is_immutable():
    history = PaymentStatusHistory(
        id=uuid4(),
        payment_id=uuid4(),
        from_state=PaymentStatus.INITIATED,
        to_state=PaymentStatus.INITIATED,
        event="initiated",
        created_at=datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
    )

    with pytest.raises(FrozenInstanceError):
        history.event = "changed"  # type: ignore[misc]
