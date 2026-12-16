"""HC5 (notification side): SMS provider down when a payment completes.

Required outcome: payment still completes; SMS retried 3 times (4 attempts in total) and finally
marked UNDELIVERED. Code owner: Nirmeen (notifications retry).
"""

# Until the Payment service exists, 'payment completes' is represented by a subscriber that runs before Notifications; the full payment flow is added when it lands.

import asyncio
from uuid import uuid4

import httpx2 as httpx
import pytest

from mocks.sms.app import create_app
from src.notifications.models import NotificationChannel, NotificationStatus
from src.notifications.senders import (
    EmailSender,
    PushSender,
    Recipient,
    SmsSender,
)
from src.notifications.service import NotificationService
from src.notifications.templates import RenderedMessage
from src.payment.events import PaymentCompleted, PaymentEvent, PaymentFailed
from src.shared.events import DomainEvent, InMemoryEventPublisher
from src.shared.money import Money
from tests.fakes.notifications import FakeSleep, InMemoryNotificationRepository

pytestmark = [pytest.mark.hard_case, pytest.mark.integration]

BASE_URL = "http://sms-mock:9004"
REFERENCE = "PL-20261210-000123"
PHONE = "01012345678"
EMAIL = "user@example.com"


class FlakyTransport(httpx.AsyncBaseTransport):
    def __init__(self, transport: httpx.AsyncBaseTransport) -> None:
        self.transport = transport
        self.failed_requests = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if (
            request.method == "POST"
            and request.url.path == "/sms/send"
            and self.failed_requests < 2
        ):
            self.failed_requests += 1
            return httpx.Response(
                503,
                json={"error_code": "SERVICE_UNAVAILABLE"},
                request=request,
            )
        return await self.transport.handle_async_request(request)

    async def aclose(self) -> None:
        await self.transport.aclose()


class RecordingPushSender(PushSender):
    def __init__(self) -> None:
        super().__init__()
        self.messages: list[RenderedMessage] = []

    async def send(
        self,
        recipient: Recipient,
        message: RenderedMessage,
        reference: str,
    ) -> None:
        self.messages.append(message)
        await super().send(recipient, message, reference)


def _service(
    client: httpx.AsyncClient,
    sleep: FakeSleep,
    push_sender: PushSender | None = None,
) -> tuple[NotificationService, InMemoryNotificationRepository]:
    repository = InMemoryNotificationRepository()
    senders = {
        NotificationChannel.SMS: SmsSender(client, BASE_URL),
        NotificationChannel.PUSH: push_sender or PushSender(),
        NotificationChannel.EMAIL: EmailSender(),
    }
    return NotificationService(repository, senders, sleep), repository


def _completed_event() -> PaymentCompleted:
    return PaymentCompleted(
        payment_id=uuid4(),
        reference=REFERENCE,
        customer_id=uuid4(),
        customer_phone=PHONE,
        customer_email=EMAIL,
        biller_code="ELECTROCO",
        amount=Money("350.00"),
        fee_amount=Money("2.50"),
        total=Money("352.50"),
    )


def _failed_event() -> PaymentFailed:
    return PaymentFailed(
        payment_id=uuid4(),
        reference=REFERENCE,
        customer_id=uuid4(),
        customer_phone=PHONE,
        customer_email=EMAIL,
        biller_code="ELECTROCO",
        amount=Money("350.00"),
        fee_amount=Money("2.50"),
        total=Money("352.50"),
        failure_reason="INSUFFICIENT_FUNDS",
    )


def test_hc5_sms_down_payment_completes_and_sms_is_undelivered():
    async def scenario() -> None:
        app = create_app(sleep=_async_noop)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=BASE_URL,
        ) as client:
            behavior_response = await client.post(
                "/_control/behavior",
                json={"mode": "down"},
            )
            assert behavior_response.status_code == 200

            sleep = FakeSleep()
            service, repository = _service(client, sleep)
            payment_log: list[str] = []

            async def record_payment(event: DomainEvent) -> None:
                payment_log.append("payment_completed")

            publisher = InMemoryEventPublisher()
            publisher.subscribe(PaymentEvent, record_payment)
            publisher.subscribe(PaymentEvent, service.handle)
            await publisher.publish(_completed_event())

            assert payment_log == ["payment_completed"]

            sms_row = repository.row_for(NotificationChannel.SMS)
            push_row = repository.row_for(NotificationChannel.PUSH)
            email_row = repository.row_for(NotificationChannel.EMAIL)
            assert sms_row is not None
            assert push_row is not None
            assert email_row is not None
            assert sms_row.status is NotificationStatus.UNDELIVERED
            assert sms_row.attempts == 4
            assert push_row.status is NotificationStatus.SENT
            assert email_row.status is NotificationStatus.SENT
            assert sleep.delays == [1.0, 2.0, 4.0]

            requests_response = await client.get("/_control/requests")
            assert requests_response.status_code == 200
            requests = requests_response.json()
            assert len(requests) == 4
            assert all(request["method"] == "POST" for request in requests)
            assert all(request["path"] == "/sms/send" for request in requests)
            assert all(request["reference"] == REFERENCE for request in requests)
            assert all(request["response_status"] == 503 for request in requests)

            messages_response = await client.get("/sms/messages")
            assert messages_response.status_code == 200
            assert messages_response.json() == []

    asyncio.run(scenario())


def test_hc5_sms_recovers_during_retries():
    async def scenario() -> None:
        app = create_app(sleep=_async_noop)
        transport = FlakyTransport(httpx.ASGITransport(app=app))
        async with httpx.AsyncClient(transport=transport, base_url=BASE_URL) as client:
            sleep = FakeSleep()
            service, repository = _service(client, sleep)
            payment_log: list[str] = []

            async def record_payment(event: DomainEvent) -> None:
                payment_log.append("payment_completed")

            publisher = InMemoryEventPublisher()
            publisher.subscribe(PaymentEvent, record_payment)
            publisher.subscribe(PaymentEvent, service.handle)
            await publisher.publish(_completed_event())

            assert payment_log == ["payment_completed"]
            sms_row = repository.row_for(NotificationChannel.SMS)
            assert sms_row is not None
            assert sms_row.status is NotificationStatus.SENT
            assert sms_row.attempts == 3
            assert sleep.delays == [1.0, 2.0]

            messages_response = await client.get("/sms/messages")
            assert messages_response.status_code == 200
            assert len(messages_response.json()) == 1

            requests_response = await client.get("/_control/requests")
            assert requests_response.status_code == 200
            assert len(requests_response.json()) == 1

    asyncio.run(scenario())


def test_hc5_other_channels_unaffected_when_sms_down():
    async def scenario() -> None:
        app = create_app(sleep=_async_noop)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=BASE_URL,
        ) as client:
            behavior_response = await client.post(
                "/_control/behavior",
                json={"mode": "down"},
            )
            assert behavior_response.status_code == 200

            sleep = FakeSleep()
            push_sender = RecordingPushSender()
            service, repository = _service(client, sleep, push_sender)
            payment_log: list[str] = []

            async def record_payment(event: DomainEvent) -> None:
                payment_log.append("payment_completed")

            publisher = InMemoryEventPublisher()
            publisher.subscribe(PaymentEvent, record_payment)
            publisher.subscribe(PaymentEvent, service.handle)
            await publisher.publish(_failed_event())

            assert payment_log == ["payment_completed"]
            sms_row = repository.row_for(NotificationChannel.SMS)
            push_row = repository.row_for(NotificationChannel.PUSH)
            email_row = repository.row_for(NotificationChannel.EMAIL)
            assert sms_row is not None
            assert push_row is not None
            assert email_row is not None
            assert sms_row.status is NotificationStatus.UNDELIVERED
            assert push_row.status is NotificationStatus.SENT
            assert email_row.status is NotificationStatus.SENT
            assert len(push_sender.messages) == 1
            assert "INSUFFICIENT_FUNDS" in push_sender.messages[0].body

    asyncio.run(scenario())


async def _async_noop(seconds: float) -> None:
    return None
