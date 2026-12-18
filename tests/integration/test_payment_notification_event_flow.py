from __future__ import annotations

import asyncio
import os
from uuid import uuid4

import aio_pika
import httpx2 as httpx
import pytest
from sqlalchemy import select

from src.notifications.models import Notification
from src.notifications.repository import SqlNotificationRepository
from src.notifications.senders import Recipient
from src.notifications.service import DELIVERY_ORDER, NotificationService
from src.notifications.templates import RenderedMessage
from src.payment.events import PaymentCompleted, PaymentFailed, PaymentUnknown
from src.payment.models import Payment, PaymentStatus
from src.payment.ports.biller import BillerOutcome, BillerResult
from src.payment.services.initiation import create_payment
from src.payment.services.processing import apply_biller_result
from src.shared.broker.publisher import RabbitMqEventPublisher
from src.shared.broker.serialization import deserialize_event
from src.shared.broker.topology import EVENTS_EXCHANGE, declare_topology
from src.shared.money import Money
from src.workers.notifications import handle_notification_message
from tests.fakes.payment import FakeBillerAdapter, FakeBillerProvider
from tests.hard_cases.payment_support import (
    payment_request,
    seed_biller_service,
    token_for,
    wallet_balances,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not os.getenv("TEST_DATABASE_URL") or not os.getenv("RABBITMQ_URL"),
        reason="TEST_DATABASE_URL and RABBITMQ_URL are required",
    ),
]


class _SuccessfulSender:
    def __init__(self) -> None:
        self.calls = 0

    async def send(
        self,
        recipient: Recipient,
        message: RenderedMessage,
        reference: str,
    ) -> None:
        self.calls += 1


async def test_payment_outcomes_reach_notifications_once(
    async_funded_wallet,
    async_session_factory,
    clock,
) -> None:
    customer = await async_funded_wallet("1000.00")
    service_id = await seed_biller_service(
        async_session_factory,
        code="ELECTROCO",
        name="Electricity",
        field_name="meter_number",
    )
    rabbit_connection = await aio_pika.connect_robust(os.environ["RABBITMQ_URL"])
    rabbit_channel = await rabbit_connection.channel()
    await declare_topology(rabbit_channel)
    exchange = await rabbit_channel.get_exchange(EVENTS_EXCHANGE)
    queue = await rabbit_channel.declare_queue(
        f"test.notifications.{uuid4().hex}",
        exclusive=True,
        auto_delete=True,
    )
    await queue.bind(exchange, routing_key="payment.*")
    publisher = await RabbitMqEventPublisher.connect(os.environ["RABBITMQ_URL"])
    senders = {channel: _SuccessfulSender() for channel in DELIVERY_ORDER}

    def service_factory(session, client) -> NotificationService:
        return NotificationService(
            SqlNotificationRepository(session),
            senders,
            asyncio.sleep,
            max_retries=0,
        )

    async def consume(body: bytes) -> None:
        async with httpx.AsyncClient() as client:
            await handle_notification_message(
                body,
                async_session_factory,
                client,
                service_factory=service_factory,
            )

    async def receive_event():
        message = await queue.get(timeout=10, fail=True)
        event = deserialize_event(message.body)
        await message.ack()
        return message.body, event

    try:
        completed_provider = FakeBillerProvider(
            {
                "ELECTROCO": FakeBillerAdapter(
                    payment_results=[
                        BillerResult(
                            outcome=BillerOutcome.CONFIRMED,
                            biller_transaction_id="EC-INTEGRATION-COMPLETED",
                        )
                    ]
                )
            }
        )
        async with async_session_factory() as session:
            completed = await create_payment(
                session,
                token_for(customer),
                payment_request(
                    service_id,
                    idempotency_key=f"event-flow-{uuid4()}",
                    fields={"meter_number": "10000001"},
                ),
                biller_provider=completed_provider,
                publisher=publisher,
                clock=clock,
            )
        assert completed.state is PaymentStatus.COMPLETED
        completed_body, completed_event = await receive_event()
        assert isinstance(completed_event, PaymentCompleted)
        async with async_session_factory() as session:
            committed = await session.get(Payment, completed.id)
            assert committed is not None
            assert committed.state is PaymentStatus.COMPLETED
        await consume(completed_body)
        async with async_session_factory() as session:
            completed_rows = (
                await session.scalars(
                    select(Notification).where(
                        Notification.payment_id == completed.id
                    )
                )
            ).all()
            assert len(completed_rows) == len(DELIVERY_ORDER)
        await consume(completed_body)
        async with async_session_factory() as session:
            redelivered_rows = (
                await session.scalars(
                    select(Notification).where(
                        Notification.payment_id == completed.id
                    )
                )
            ).all()
            assert len(redelivered_rows) == len(DELIVERY_ORDER)
        assert all(sender.calls == 1 for sender in senders.values())

        unknown_customer = await async_funded_wallet("1000.00")
        unknown_provider = FakeBillerProvider(
            {
                "ELECTROCO": FakeBillerAdapter(
                    payment_results=[BillerResult(outcome=BillerOutcome.TIMEOUT)]
                )
            }
        )
        async with async_session_factory() as session:
            unknown = await create_payment(
                session,
                token_for(unknown_customer),
                payment_request(
                    service_id,
                    idempotency_key=f"late-refusal-{uuid4()}",
                    fields={"meter_number": "10000002"},
                ),
                biller_provider=unknown_provider,
                publisher=publisher,
                clock=clock,
            )
        assert unknown.state is PaymentStatus.UNKNOWN
        _, unknown_event = await receive_event()
        assert isinstance(unknown_event, PaymentUnknown)

        async with async_session_factory() as session:
            resolved = await apply_biller_result(
                session,
                unknown.reference,
                BillerResult(
                    outcome=BillerOutcome.REFUSED,
                    error_code="NOT_SETTLED",
                ),
                publisher=publisher,
                clock=clock,
            )
        assert resolved.state is PaymentStatus.REFUNDED
        available, held = await wallet_balances(
            async_session_factory, unknown_customer.id
        )
        assert available == Money("1000.00")
        assert held == Money("0.00")
        failed_body, failed_event = await receive_event()
        assert isinstance(failed_event, PaymentFailed)
        async with async_session_factory() as session:
            committed = await session.get(Payment, unknown.id)
            assert committed is not None
            assert committed.state is PaymentStatus.REFUNDED
        await consume(failed_body)
        async with async_session_factory() as session:
            failed_rows = (
                await session.scalars(
                    select(Notification).where(Notification.payment_id == unknown.id)
                )
            ).all()
            assert len(failed_rows) == len(DELIVERY_ORDER)
    finally:
        await publisher.close()
        await queue.delete(if_unused=False, if_empty=False)
        await rabbit_channel.close()
        await rabbit_connection.close()
