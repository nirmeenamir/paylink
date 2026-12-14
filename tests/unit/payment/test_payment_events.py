from __future__ import annotations

import asyncio
from dataclasses import FrozenInstanceError, fields
from uuid import UUID, uuid4

import pytest

from src.payment.events import (
    PaymentCompleted,
    PaymentEvent,
    PaymentFailed,
    PaymentRefunded,
    PaymentUnknown,
)
from src.shared.events import DomainEvent, InMemoryEventPublisher
from src.shared.money import Money

pytestmark = pytest.mark.unit


def _common_kwargs() -> dict[str, object]:
    return {
        "payment_id": uuid4(),
        "reference": "PL-20261210-000123",
        "customer_id": uuid4(),
        "customer_phone": "+201000000000",
        "customer_email": "sara@example.com",
        "biller_code": "ELECTROCO",
        "amount": Money("350.00"),
        "fee_amount": Money("2.50"),
        "total": Money("352.50"),
    }


def test_payment_event_subclasses_include_notification_fields():
    notification_fields = {
        "customer_id",
        "customer_phone",
        "customer_email",
        "biller_code",
        "amount",
        "fee_amount",
    }

    for event_type in (
        PaymentCompleted,
        PaymentFailed,
        PaymentUnknown,
        PaymentRefunded,
    ):
        assert notification_fields <= {event_field.name for event_field in fields(event_type)}


def test_payment_completed_accepts_notification_fields_and_optional_email():
    kwargs = _common_kwargs()
    kwargs.pop("customer_email")
    event = PaymentCompleted(**kwargs)

    assert isinstance(event, PaymentEvent)
    assert event.customer_email is None
    assert event.amount == Money("350.00")
    assert event.fee_amount == Money("2.50")


def test_payment_failed_exposes_failure_reason_and_notification_fields():
    kwargs = _common_kwargs()
    event = PaymentFailed(**kwargs, failure_reason="PAYMENT_REJECTED")

    assert event.failure_reason == "PAYMENT_REJECTED"
    assert event.customer_id == kwargs["customer_id"]
    assert event.customer_phone == "+201000000000"
    assert event.customer_email == "sara@example.com"
    assert event.biller_code == "ELECTROCO"
    assert event.amount == Money("350.00")
    assert event.fee_amount == Money("2.50")


@pytest.mark.parametrize(
    "event_type",
    [PaymentUnknown, PaymentRefunded],
)
def test_other_payment_events_build_with_common_kwargs_and_total(event_type):
    event = event_type(**_common_kwargs())

    assert event.total == Money("352.50")
    assert event.amount == Money("350.00")
    assert event.fee_amount == Money("2.50")


@pytest.mark.parametrize(
    "missing_field",
    ["customer_id", "customer_phone", "biller_code", "amount", "fee_amount"],
)
def test_payment_completed_requires_notification_fields(missing_field):
    kwargs = _common_kwargs()
    kwargs.pop(missing_field)

    with pytest.raises(TypeError):
        PaymentCompleted(**kwargs)


def test_existing_payment_fields_keep_their_relative_order():
    field_names = [event_field.name for event_field in fields(PaymentFailed)]
    existing_fields = ("payment_id", "reference", "total", "failure_reason")
    positions = [field_names.index(name) for name in existing_fields]

    assert positions == sorted(positions)


def test_payment_events_are_frozen():
    event = PaymentCompleted(**_common_kwargs())

    with pytest.raises(FrozenInstanceError):
        event.customer_phone = "+201111111111"


def test_event_metadata_has_uuid_and_timezone_aware_timestamp():
    event = PaymentCompleted(**_common_kwargs())

    assert isinstance(event.event_id, UUID)
    assert event.occurred_at.utcoffset() is not None


def test_publisher_dispatches_completed_event_with_fields_intact():
    publisher = InMemoryEventPublisher()
    received: list[DomainEvent] = []

    async def handler(event: DomainEvent) -> None:
        received.append(event)

    publisher.subscribe(PaymentEvent, handler)
    event = PaymentCompleted(**_common_kwargs())

    asyncio.run(publisher.publish(event))

    assert received == [event]
    received_event = received[0]
    assert isinstance(received_event, PaymentCompleted)
    assert received_event.customer_id == event.customer_id
    assert received_event.customer_phone == event.customer_phone
    assert received_event.customer_email == event.customer_email
    assert received_event.biller_code == event.biller_code
    assert received_event.amount == event.amount
    assert received_event.fee_amount == event.fee_amount
