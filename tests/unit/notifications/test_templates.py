from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

import pytest

from src.notifications.models import NotificationChannel
from src.notifications.templates import (
    PAYMENT_COMPLETED,
    PAYMENT_FAILED,
    PAYMENT_REFUNDED,
    PAYMENT_UNKNOWN,
    render,
    template_for,
)
from src.payment.events import (
    PaymentCompleted,
    PaymentEvent,
    PaymentFailed,
    PaymentRefunded,
    PaymentUnknown,
)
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


def _event(
    event_type: type[PaymentEvent],
    failure_reason: str = "PAYMENT_REJECTED",
) -> PaymentEvent:
    kwargs = _common_kwargs()
    if event_type is PaymentFailed:
        return PaymentFailed(**kwargs, failure_reason=failure_reason)
    return event_type(**kwargs)


@pytest.mark.parametrize(
    ("event_type", "expected_template"),
    [
        (PaymentCompleted, PAYMENT_COMPLETED),
        (PaymentFailed, PAYMENT_FAILED),
        (PaymentUnknown, PAYMENT_UNKNOWN),
        (PaymentRefunded, PAYMENT_REFUNDED),
    ],
)
def test_template_for_returns_event_template(event_type, expected_template):
    assert template_for(_event(event_type)) == expected_template


def test_template_for_rejects_other_payment_event_subclass():
    @dataclass(frozen=True, slots=True, kw_only=True)
    class OtherPaymentEvent(PaymentEvent):
        pass

    kwargs = _common_kwargs()
    kwargs.pop("total")
    with pytest.raises(ValueError):
        template_for(OtherPaymentEvent(**kwargs))


@pytest.mark.parametrize(
    ("event_type", "template"),
    [
        (PaymentCompleted, PAYMENT_COMPLETED),
        (PaymentFailed, PAYMENT_FAILED),
        (PaymentUnknown, PAYMENT_UNKNOWN),
        (PaymentRefunded, PAYMENT_REFUNDED),
    ],
)
@pytest.mark.parametrize(
    "channel",
    [NotificationChannel.SMS, NotificationChannel.PUSH, NotificationChannel.EMAIL],
)
def test_every_template_renders_for_every_channel(event_type, template, channel):
    message = render(template, _event(event_type), channel)

    assert "PL-20261210-000123" in message.body
    assert "352.50 EGP" in message.body


@pytest.mark.parametrize(
    "event_type",
    [PaymentCompleted, PaymentFailed, PaymentUnknown, PaymentRefunded],
)
def test_sms_bodies_are_limited_to_160_characters_and_have_no_subject(event_type):
    message = render(
        template_for(_event(event_type)),
        _event(event_type),
        NotificationChannel.SMS,
    )

    assert len(message.body) <= 160
    assert message.subject == ""


def test_long_failure_reason_is_truncated_only_in_sms():
    event = _event(PaymentFailed, failure_reason="R" * 400)
    sms = render(PAYMENT_FAILED, event, NotificationChannel.SMS)
    push = render(PAYMENT_FAILED, event, NotificationChannel.PUSH)
    reason_part = sms.body.split("failed: ", maxsplit=1)[1].split(
        " Your money was returned to your wallet.", maxsplit=1
    )[0]

    assert len(sms.body) <= 160
    assert "PL-20261210-000123" in sms.body
    assert "352.50 EGP" in sms.body
    assert reason_part.endswith("...")
    assert "R" * 400 in push.body


def test_short_failure_reason_is_unchanged_in_sms():
    message = render(
        PAYMENT_FAILED,
        _event(PaymentFailed, failure_reason="Payment declined"),
        NotificationChannel.SMS,
    )

    assert "failed: Payment declined Your money was returned to your wallet." in message.body
    assert "..." not in message.body


@pytest.mark.parametrize(
    "channel",
    [NotificationChannel.PUSH, NotificationChannel.EMAIL],
)
def test_push_and_email_include_amount_fee_and_total_lines(channel):
    message = render(PAYMENT_COMPLETED, _event(PaymentCompleted), channel)

    assert "Amount: 350.00 EGP" in message.body.splitlines()
    assert "Fee: 2.50 EGP" in message.body.splitlines()
    assert "Total: 352.50 EGP" in message.body.splitlines()


def test_failed_message_says_money_was_returned():
    message = render(
        PAYMENT_FAILED,
        _event(PaymentFailed),
        NotificationChannel.PUSH,
    )

    assert "Your money was returned to your wallet." in message.body


def test_unknown_message_says_payment_is_being_processed():
    message = render(
        PAYMENT_UNKNOWN,
        _event(PaymentUnknown),
        NotificationChannel.PUSH,
    )

    assert "is being processed" in message.body


def test_payment_failed_template_rejects_completed_event():
    with pytest.raises(ValueError):
        render(
            PAYMENT_FAILED,
            _event(PaymentCompleted),
            NotificationChannel.SMS,
        )


def test_render_rejects_unknown_template():
    with pytest.raises(ValueError):
        render(
            "payment_missing",
            _event(PaymentCompleted),
            NotificationChannel.SMS,
        )
