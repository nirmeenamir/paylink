from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from src.notifications.models import NotificationChannel, NotificationStatus
from src.notifications.senders import DeliveryError, Recipient
from src.notifications.service import NotificationService
from src.notifications.templates import (
    PAYMENT_COMPLETED,
    PAYMENT_FAILED,
    PAYMENT_REFUNDED,
    PAYMENT_UNKNOWN,
)
from src.payment.events import (
    PaymentCompleted,
    PaymentEvent,
    PaymentFailed,
    PaymentRefunded,
    PaymentUnknown,
)
from src.shared.money import Money
from tests.fakes.notifications import (
    FakeSleep,
    InMemoryNotificationRepository,
    NotificationRow,
    ScriptedSender,
)

pytestmark = pytest.mark.unit

CHANNELS = (
    NotificationChannel.SMS,
    NotificationChannel.PUSH,
    NotificationChannel.EMAIL,
)


def _common_kwargs() -> dict[str, object]:
    return {
        "payment_id": uuid4(),
        "reference": "PL-20261210-000123",
        "customer_id": uuid4(),
        "customer_phone": "+201000000000",
        "customer_email": "user@example.com",
        "biller_code": "ELECTROCO",
        "amount": Money("350.00"),
        "fee_amount": Money("2.50"),
        "total": Money("352.50"),
    }


def _event(
    event_type: type[PaymentEvent] = PaymentCompleted,
    *,
    failure_reason: str = "PAYMENT_REJECTED",
    customer_email: str | None = "user@example.com",
    event_id: UUID | None = None,
) -> PaymentEvent:
    kwargs = _common_kwargs()
    kwargs["customer_email"] = customer_email
    if event_id is not None:
        kwargs["event_id"] = event_id
    if event_type is PaymentFailed:
        return PaymentFailed(**kwargs, failure_reason=failure_reason)
    return event_type(**kwargs)


def _setup(
    *,
    outcomes: dict[NotificationChannel, list[Exception | None]] | None = None,
    fail_add_for: set[NotificationChannel] | None = None,
    max_retries: int = 3,
    retry_delays: tuple[float, ...] = (1.0, 2.0, 4.0),
) -> tuple[
    NotificationService,
    InMemoryNotificationRepository,
    dict[NotificationChannel, ScriptedSender],
    FakeSleep,
]:
    repository = InMemoryNotificationRepository(fail_add_for=fail_add_for)
    senders = {
        channel: ScriptedSender(channel, (outcomes or {}).get(channel, []))
        for channel in CHANNELS
    }
    sleep = FakeSleep()
    service = NotificationService(
        repository,
        senders,
        sleep,
        max_retries=max_retries,
        retry_delays=retry_delays,
    )
    return service, repository, senders, sleep


def _row_for(
    repository: InMemoryNotificationRepository,
    channel: NotificationChannel,
) -> NotificationRow:
    row = repository.row_for(channel)
    assert row is not None
    return row


def test_completed_event_sends_one_notification_per_channel() -> None:
    service, repository, senders, sleep = _setup()

    asyncio.run(service.handle(_event()))

    assert [row.channel for row in repository.rows] == list(CHANNELS)
    assert all(row.status is NotificationStatus.SENT for row in repository.rows)
    assert all(row.attempts == 1 for row in repository.rows)
    assert all(len(sender.calls) == 1 for sender in senders.values())
    assert sleep.delays == []


def test_hc5_sms_delivery_failure_retries_four_times_and_continues() -> None:
    service, repository, senders, sleep = _setup(
        outcomes={
            NotificationChannel.SMS: [DeliveryError("offline")] * 4,
        }
    )

    asyncio.run(service.handle(_event()))

    sms_row = _row_for(repository, NotificationChannel.SMS)
    assert sms_row.status is NotificationStatus.UNDELIVERED
    assert sms_row.attempts == 4
    assert len(senders[NotificationChannel.SMS].calls) == 4
    assert sleep.delays == [1.0, 2.0, 4.0]
    assert _row_for(repository, NotificationChannel.PUSH).status is NotificationStatus.SENT
    assert _row_for(repository, NotificationChannel.EMAIL).status is NotificationStatus.SENT


def test_sms_failure_twice_then_success_retries_with_expected_delays() -> None:
    service, repository, _, sleep = _setup(
        outcomes={
            NotificationChannel.SMS: [
                DeliveryError("offline"),
                DeliveryError("offline"),
                None,
            ],
        }
    )

    asyncio.run(service.handle(_event()))

    sms_row = _row_for(repository, NotificationChannel.SMS)
    assert sms_row.status is NotificationStatus.SENT
    assert sms_row.attempts == 3
    assert sleep.delays == [1.0, 2.0]


def test_sms_failure_three_times_then_success_uses_four_attempts() -> None:
    service, repository, _, _ = _setup(
        outcomes={
            NotificationChannel.SMS: [
                DeliveryError("offline"),
                DeliveryError("offline"),
                DeliveryError("offline"),
                None,
            ],
        }
    )

    asyncio.run(service.handle(_event()))

    sms_row = _row_for(repository, NotificationChannel.SMS)
    assert sms_row.status is NotificationStatus.SENT
    assert sms_row.attempts == 4


def test_zero_max_retries_makes_one_attempt_without_sleeping() -> None:
    service, repository, senders, sleep = _setup(
        outcomes={NotificationChannel.SMS: [DeliveryError("offline")]},
        max_retries=0,
    )

    asyncio.run(service.handle(_event()))

    sms_row = _row_for(repository, NotificationChannel.SMS)
    assert sms_row.status is NotificationStatus.UNDELIVERED
    assert sms_row.attempts == 1
    assert len(senders[NotificationChannel.SMS].calls) == 1
    assert sleep.delays == []


def test_handle_is_idempotent_for_same_event_id() -> None:
    service, repository, senders, _ = _setup()
    event = _event()

    asyncio.run(service.handle(event))
    asyncio.run(service.handle(event))

    assert len(repository.rows) == 3
    assert all(len(sender.calls) == 1 for sender in senders.values())

    asyncio.run(service.handle(replace(event, event_id=uuid4())))

    assert len(repository.rows) == 6
    assert all(len(sender.calls) == 2 for sender in senders.values())


def test_existing_sms_notification_is_skipped() -> None:
    service, repository, senders, _ = _setup()
    event = _event()
    repository.add_if_absent(
        event_id=event.event_id,
        user_id=event.customer_id,
        payment_id=event.payment_id,
        channel=NotificationChannel.SMS,
        template=PAYMENT_COMPLETED,
    )

    asyncio.run(service.handle(event))

    assert len(repository.rows) == 3
    assert senders[NotificationChannel.SMS].calls == []
    assert len(senders[NotificationChannel.PUSH].calls) == 1
    assert len(senders[NotificationChannel.EMAIL].calls) == 1


def test_runtime_error_from_push_does_not_escape_or_stop_email() -> None:
    service, repository, senders, _ = _setup(
        outcomes={
            NotificationChannel.PUSH: [RuntimeError("boom") for _ in range(4)],
        }
    )

    asyncio.run(service.handle(_event()))

    push_row = _row_for(repository, NotificationChannel.PUSH)
    assert push_row.status is NotificationStatus.UNDELIVERED
    assert push_row.attempts == 4
    assert len(senders[NotificationChannel.EMAIL].calls) == 1
    assert _row_for(repository, NotificationChannel.EMAIL).status is NotificationStatus.SENT


def test_failure_adding_sms_record_does_not_stop_later_channels() -> None:
    service, repository, senders, _ = _setup(
        fail_add_for={NotificationChannel.SMS},
    )

    asyncio.run(service.handle(_event()))

    assert repository.row_for(NotificationChannel.SMS) is None
    assert senders[NotificationChannel.SMS].calls == []
    assert _row_for(repository, NotificationChannel.PUSH).status is NotificationStatus.SENT
    assert _row_for(repository, NotificationChannel.EMAIL).status is NotificationStatus.SENT
    assert senders[NotificationChannel.PUSH].calls
    assert senders[NotificationChannel.EMAIL].calls


def test_sender_receives_rendered_content_recipient_and_reference() -> None:
    service, _, senders, _ = _setup()
    event = _event()

    asyncio.run(service.handle(event))

    recipient, message, reference = senders[NotificationChannel.SMS].calls[0]
    assert isinstance(recipient, Recipient)
    assert event.reference in message.body
    assert "352.50 EGP" in message.body
    assert recipient.user_id == event.customer_id
    assert recipient.phone == event.customer_phone
    assert recipient.email == event.customer_email
    assert reference == event.reference


def test_recipient_email_is_none_when_event_has_no_email() -> None:
    service, _, senders, _ = _setup()

    asyncio.run(service.handle(_event(customer_email=None)))

    recipient, _, _ = senders[NotificationChannel.SMS].calls[0]
    assert recipient.email is None


@pytest.mark.parametrize("address", [None, "", " \t "])
def test_missing_email_skips_channel_without_attempt_or_retry(
    address: str | None,
) -> None:
    service, repository, senders, sleep = _setup()
    event = replace(_event(), customer_email=address)

    asyncio.run(service.handle(event))

    assert repository.row_for(NotificationChannel.EMAIL) is None
    assert senders[NotificationChannel.EMAIL].calls == []
    assert sleep.delays == []
    assert repository.row_for(NotificationChannel.SMS) is not None
    assert repository.row_for(NotificationChannel.PUSH) is not None


@pytest.mark.parametrize("address", [None, "", " \t "])
def test_missing_phone_skips_channel_without_attempt_or_retry(
    address: str | None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    service, repository, senders, sleep = _setup()
    event = replace(_event(), customer_phone=address)

    asyncio.run(service.handle(event))

    assert repository.row_for(NotificationChannel.SMS) is None
    assert senders[NotificationChannel.SMS].calls == []
    assert sleep.delays == []
    assert repository.row_for(NotificationChannel.PUSH) is not None
    assert repository.row_for(NotificationChannel.EMAIL) is not None
    assert not [
        record for record in caplog.records if record.levelno >= logging.ERROR
    ]


def test_payment_failed_uses_failure_template_and_renders_reason() -> None:
    service, repository, senders, _ = _setup()

    asyncio.run(
        service.handle(
            _event(PaymentFailed, failure_reason="INSUFFICIENT_FUNDS")
        )
    )

    assert all(row.status is NotificationStatus.SENT for row in repository.rows)
    assert all(row.template == PAYMENT_FAILED for row in repository.rows)
    push_message = senders[NotificationChannel.PUSH].calls[0][1]
    assert "INSUFFICIENT_FUNDS" in push_message.body


@pytest.mark.parametrize(
    ("event_type", "template"),
    [
        (PaymentUnknown, PAYMENT_UNKNOWN),
        (PaymentRefunded, PAYMENT_REFUNDED),
    ],
)
def test_unknown_and_refunded_events_send_three_notifications(
    event_type: type[PaymentEvent],
    template: str,
) -> None:
    service, repository, _, _ = _setup()

    asyncio.run(service.handle(_event(event_type)))

    assert len(repository.rows) == 3
    assert all(row.status is NotificationStatus.SENT for row in repository.rows)
    assert all(row.template == template for row in repository.rows)


def test_default_retry_configuration_matches_hc5_behavior() -> None:
    repository = InMemoryNotificationRepository()
    senders = {
        channel: ScriptedSender(
            channel,
            [DeliveryError("offline")] * 4
            if channel is NotificationChannel.SMS
            else [],
        )
        for channel in CHANNELS
    }
    sleep = FakeSleep()
    service = NotificationService(repository, senders, sleep)

    asyncio.run(service.handle(_event()))

    sms_row = _row_for(repository, NotificationChannel.SMS)
    assert sms_row.status is NotificationStatus.UNDELIVERED
    assert sms_row.attempts == 4
    assert sleep.delays == [1.0, 2.0, 4.0]
