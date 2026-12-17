from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest

from src.payment.events import PaymentCompleted, PaymentFailed, PaymentUnknown
from src.shared.broker.serialization import (
    DeserializationError,
    deserialize_event,
    serialize_event,
)
from src.shared.money import Money

pytestmark = pytest.mark.unit


def _event(event_type: type):
    values = {
        "event_id": UUID("00000000-0000-4000-8000-000000000001"),
        "occurred_at": datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        "payment_id": UUID("00000000-0000-4000-8000-000000000002"),
        "reference": "PL-EXAMPLE-001",
        "customer_id": UUID("00000000-0000-4000-8000-000000000003"),
        "customer_phone": "REDACTED",
        "customer_email": None,
        "biller_code": "ELECTROCO",
        "amount": Money(Decimal("100.00")),
        "fee_amount": Money(Decimal("2.50")),
        "total": Money(Decimal("102.50")),
    }
    if event_type is PaymentFailed:
        values["failure_reason"] = "Biller declined the payment"
    return event_type(**values)


@pytest.mark.parametrize(
    "event_type",
    [PaymentCompleted, PaymentFailed, PaymentUnknown],
)
def test_payment_event_round_trip_preserves_types_and_optional_fields(
    event_type: type,
) -> None:
    event = _event(event_type)

    decoded = deserialize_event(serialize_event(event))

    assert decoded == event
    assert decoded.customer_email is None
    assert isinstance(decoded.amount, Money)
    assert isinstance(decoded.amount.amount, Decimal)
    assert decoded.amount.amount == Decimal("100.00")


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (b"{broken", "valid JSON"),
        (
            b'{"type":"PaymentRefunded","event_id":"x","occurred_at":"x","data":{}}',
            "Unknown event type",
        ),
    ],
)
def test_invalid_or_unknown_event_raises_deserialization_error(
    payload: bytes,
    message: str,
) -> None:
    with pytest.raises(DeserializationError, match=message):
        deserialize_event(payload)
