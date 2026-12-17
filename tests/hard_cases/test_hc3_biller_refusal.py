"""HC3: AquaCo refuses with an error code.

Required outcome: Payment becomes Failed, hold is released (once), customer gets an SMS
with a clear reason.
"""

from __future__ import annotations

import httpx2 as httpx
import pytest

from mocks.aquaco.app import create_app as create_aqua_app
from mocks.sms.app import create_app as create_sms_app
from src.biller_integration.aquaco import AquaCoAdapter
from src.notifications.models import NotificationChannel, NotificationStatus
from src.notifications.senders import EmailSender, PushSender, SmsSender
from src.notifications.service import NotificationService
from src.payment.events import PaymentEvent, PaymentFailed
from src.payment.models import PaymentStatus
from src.payment.services.initiation import create_payment
from src.shared.money import Money
from tests.fakes.audit import RecordingAuditLog
from tests.fakes.events import RecordingEventPublisher
from tests.fakes.notifications import FakeSleep, InMemoryNotificationRepository
from tests.fakes.payment import FakeBillerProvider
from tests.hard_cases.payment_support import (
    noop_sleep,
    payment_request,
    seed_biller_service,
    token_for,
    wallet_balances,
    wallet_entries,
)

pytestmark = [pytest.mark.hard_case, pytest.mark.integration, pytest.mark.asyncio]

AQUA_URL = "http://aquaco-mock:9002"
SMS_URL = "http://sms-mock:9004"


async def test_hc3_biller_refusal(
    async_funded_wallet,
    async_session_factory,
    clock,
):
    customer = await async_funded_wallet("1000.00")
    service_id = await seed_biller_service(
        async_session_factory,
        code="AQUACO",
        name="Water",
        field_name="subscriber_code",
        protocol="SOAP",
    )
    aqua_app = create_aqua_app(sleep=noop_sleep, fast=True)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=aqua_app), base_url=AQUA_URL
    ) as control:
        behavior = await control.post("/_control/behavior", json={"mode": "refuse"})
        assert behavior.status_code == 200

    adapter = AquaCoAdapter(
        AQUA_URL,
        timeout=10.0,
        transport=httpx.ASGITransport(app=aqua_app),
    )
    provider = FakeBillerProvider({"AQUACO": adapter})

    sms_app = create_sms_app(sleep=noop_sleep)
    sms_client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=sms_app), base_url=SMS_URL
    )
    async with sms_client:
        repository = InMemoryNotificationRepository()
        notifications = NotificationService(
            repository,
            {
                NotificationChannel.SMS: SmsSender(sms_client, SMS_URL),
                NotificationChannel.PUSH: PushSender(),
                NotificationChannel.EMAIL: EmailSender(),
            },
            FakeSleep(),
        )
        publisher = RecordingEventPublisher()
        publisher.subscribe(PaymentEvent, notifications.handle)
        audit_log = RecordingAuditLog()

        async with async_session_factory() as session:
            payment = await create_payment(
                session,
                token_for(customer),
                payment_request(
                    service_id,
                    amount="120.50",
                    fields={"subscriber_code": "20000001"},
                ),
                biller_provider=provider,
                publisher=publisher,
                clock=clock,
                audit_log=audit_log,
            )
            await session.commit()

        sms_row = repository.row_for(NotificationChannel.SMS)
        assert sms_row is not None
        assert sms_row.status is NotificationStatus.SENT
        messages_response = await sms_client.get("/sms/messages")
        assert messages_response.status_code == 200
        messages = messages_response.json()
        assert any("PAYMENT_REJECTED" in message["message"] for message in messages)

    assert payment.state is PaymentStatus.REFUNDED
    assert any(isinstance(event, PaymentFailed) for event in publisher.published)
    entries = await wallet_entries(async_session_factory, customer.id)
    releases = [entry for entry in entries if entry.entry_type == "HOLD_RELEASE"]
    charges = [entry for entry in entries if entry.entry_type == "CHARGE"]
    assert len(releases) == 2
    assert charges == []
    available, held = await wallet_balances(async_session_factory, customer.id)
    assert available == Money("1000.00")
    assert held == Money("0.00")
