from __future__ import annotations

import asyncio
import json
import logging
from uuid import uuid4

import httpx2 as httpx
import pytest

from src.notifications.config import SenderSettings
from src.notifications.models import NotificationChannel
from src.notifications.senders import (
    ChannelSender,
    DeliveryError,
    EmailSender,
    PushSender,
    Recipient,
    SmsSender,
    build_senders,
)
from src.notifications.templates import RenderedMessage

pytestmark = pytest.mark.unit

BASE_URL = "http://sms-mock:9004"
PHONE = "+201000000000"
EMAIL = "customer@example.com"
MESSAGE_BODY = "Payment completed for 350.00 EGP."
REFERENCE = "PL-20261210-000123"
MESSAGE = RenderedMessage(subject="Payment completed", body=MESSAGE_BODY)


def recipient(*, email: str | None = EMAIL) -> Recipient:
    return Recipient(user_id=uuid4(), phone=PHONE, email=email)


def test_sms_sender_posts_expected_request_and_succeeds():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == f"{BASE_URL}/sms/send"
        assert json.loads(request.read()) == {
            "to": PHONE,
            "message": MESSAGE_BODY,
            "reference": REFERENCE,
        }
        return httpx.Response(200, json={"status": "SENT", "message_id": "SMS-000001"})

    async def send() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            assert await SmsSender(client, BASE_URL).send(recipient(), MESSAGE, REFERENCE) is None

    asyncio.run(send())


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503, json={"error_code": "SERVICE_UNAVAILABLE"}),
        httpx.Response(400),
        httpx.Response(200, text="not JSON"),
        httpx.Response(200, json={"status": "FAILED"}),
    ],
)
def test_sms_sender_raises_delivery_error_for_unsuccessful_responses(response):
    def handler(request: httpx.Request) -> httpx.Response:
        return response

    async def send() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await SmsSender(client, BASE_URL).send(recipient(), MESSAGE, REFERENCE)

    with pytest.raises(DeliveryError):
        asyncio.run(send())


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("connection failed"),
        httpx.ReadTimeout("request timed out"),
    ],
)
def test_sms_sender_converts_httpx_errors_to_delivery_error(error):
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    async def send() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await SmsSender(client, BASE_URL).send(recipient(), MESSAGE, REFERENCE)

    with pytest.raises(DeliveryError):
        asyncio.run(send())


def test_sms_sender_strips_trailing_slash_from_base_url():
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == f"{BASE_URL}/sms/send"
        return httpx.Response(200, json={"status": "SENT"})

    async def send() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await SmsSender(client, f"{BASE_URL}/").send(recipient(), MESSAGE, REFERENCE)

    asyncio.run(send())


def test_sms_sender_failure_log_includes_reference_but_no_sensitive_values(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error_code": "SERVICE_UNAVAILABLE"})

    async def send() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await SmsSender(client, BASE_URL).send(recipient(), MESSAGE, REFERENCE)

    caplog.set_level(logging.WARNING, logger="paylink.notifications.senders")
    with pytest.raises(DeliveryError):
        asyncio.run(send())

    assert REFERENCE in caplog.text
    assert PHONE not in caplog.text
    assert MESSAGE_BODY not in caplog.text


def test_sms_sender_success_does_not_log_sensitive_values(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "SENT"})

    async def send() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await SmsSender(client, BASE_URL).send(recipient(), MESSAGE, REFERENCE)

    caplog.set_level(logging.INFO, logger="paylink.notifications.senders")
    asyncio.run(send())

    assert PHONE not in caplog.text
    assert MESSAGE_BODY not in caplog.text
    assert caplog.text == ""


@pytest.mark.parametrize(
    ("sender", "channel"),
    [
        (PushSender(), NotificationChannel.PUSH),
        (EmailSender(), NotificationChannel.EMAIL),
    ],
)
def test_simulated_senders_succeed_and_log_only_reference_and_channel(
    sender,
    channel,
    caplog,
):
    caplog.set_level(logging.INFO, logger="paylink.notifications.senders")
    asyncio.run(sender.send(recipient(), MESSAGE, REFERENCE))

    assert len(caplog.records) == 1
    assert caplog.records[0].getMessage() == (
        f"Notification delivery reference={REFERENCE} channel={channel.value}"
    )
    assert PHONE not in caplog.text
    assert EMAIL not in caplog.text
    assert MESSAGE_BODY not in caplog.text


@pytest.mark.parametrize("email", [None, ""])
def test_email_sender_requires_an_email_address(email):
    with pytest.raises(DeliveryError, match="no email address"):
        asyncio.run(EmailSender().send(recipient(email=email), MESSAGE, REFERENCE))


@pytest.mark.parametrize("sender", [PushSender(fail=True), EmailSender(fail=True)])
def test_simulated_senders_can_fail(sender):
    with pytest.raises(DeliveryError, match="simulated failure"):
        asyncio.run(sender.send(recipient(), MESSAGE, REFERENCE))


def test_build_senders_returns_channel_keyed_senders():
    async def build() -> dict[NotificationChannel, ChannelSender]:
        async with httpx.AsyncClient() as client:
            return build_senders(client, SenderSettings(sms_base_url=BASE_URL))

    senders = asyncio.run(build())

    assert set(senders) == {
        NotificationChannel.SMS,
        NotificationChannel.PUSH,
        NotificationChannel.EMAIL,
    }
    assert all(sender.channel == channel for channel, sender in senders.items())
