from __future__ import annotations

import asyncio
import os
import time
from datetime import UTC, date, datetime
from uuid import uuid4

import aio_pika
import pytest
import pytest_asyncio
from aio_pika import ExchangeType
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.biller_catalog.models import BillerModel, BillerServiceModel
from src.identity.models import User
from src.notifications.models import Notification, NotificationChannel, NotificationStatus
from src.notifications.repository import SqlNotificationRepository
from src.notifications.senders import Recipient
from src.notifications.service import DELIVERY_ORDER, NotificationService
from src.notifications.templates import RenderedMessage
from src.payment.events import PaymentCompleted
from src.payment.models import Payment, PaymentStatus
from src.reconciliation.models import ReconciliationReportRecord
from src.shared.broker.consumer import handle_delivery
from src.shared.broker.publisher import RabbitMqEventPublisher
from src.shared.broker.serialization import deserialize_event
from src.shared.money import Money
from src.workers.notifications import handle_notification_message
from src.workers.reconciliation import handle_reconciliation_message

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not os.getenv("TEST_DATABASE_URL") or not os.getenv("RABBITMQ_URL"),
        reason="TEST_DATABASE_URL and RABBITMQ_URL are required",
    ),
]


@pytest_asyncio.fixture
async def session_factory(db_engine):
    database_url = os.environ["TEST_DATABASE_URL"].replace(
        "postgresql+psycopg://",
        "postgresql+asyncpg://",
        1,
    )
    engine = create_async_engine(database_url, pool_pre_ping=True)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def rabbit_connection():
    connection = await aio_pika.connect_robust(os.environ["RABBITMQ_URL"])
    try:
        yield connection
    finally:
        await connection.close()


class _SuccessfulSender:
    def __init__(self, channel: NotificationChannel) -> None:
        self.channel = channel
        self.calls = 0

    async def send(
        self,
        recipient: Recipient,
        message: RenderedMessage,
        reference: str,
    ) -> None:
        self.calls += 1


class _SettlementSource:
    def __init__(self, csv_text: str) -> None:
        self.csv_text = csv_text
        self.calls: list[tuple[str, date]] = []

    async def fetch(self, biller_code: str, day: date) -> str:
        self.calls.append((biller_code, day))
        return self.csv_text


def _event() -> PaymentCompleted:
    return PaymentCompleted(
        event_id=uuid4(),
        occurred_at=datetime.now(UTC),
        payment_id=uuid4(),
        reference=f"PL-TEST-{uuid4().hex[:12]}",
        customer_id=uuid4(),
        customer_phone="01012345678",
        customer_email="broker-test@example.invalid",
        biller_code="ELECTROCO",
        amount=Money("100.00"),
        fee_amount=Money("2.50"),
        total=Money("102.50"),
    )


async def _declare_test_queue(
    connection,
    exchange_name: str,
    routing_key: str,
    *,
    dead_letter: bool = False,
):
    channel = await connection.channel()
    exchange = await channel.declare_exchange(
        exchange_name,
        ExchangeType.TOPIC,
        durable=True,
    )
    arguments = (
        {"x-dead-letter-exchange": "paylink.events.dlx"}
        if dead_letter
        else None
    )
    queue = await channel.declare_queue(
        f"test.{uuid4().hex}",
        exclusive=True,
        auto_delete=True,
        arguments=arguments,
    )
    await queue.bind(exchange, routing_key=routing_key)
    return channel, exchange, queue


async def test_payment_event_delivery_is_idempotent_with_postgres(
    rabbit_connection,
    session_factory,
) -> None:
    exchange_name = f"test.paylink.{uuid4().hex}"
    channel, exchange, queue = await _declare_test_queue(
        rabbit_connection,
        exchange_name,
        "payment.*",
    )
    publisher = await RabbitMqEventPublisher.connect(
        os.environ["RABBITMQ_URL"],
        exchange_name=exchange_name,
    )
    event = _event()
    senders = {channel: _SuccessfulSender(channel) for channel in DELIVERY_ORDER}

    def service_factory(session, client) -> NotificationService:
        return NotificationService(
            SqlNotificationRepository(session),
            senders,
            asyncio.sleep,
            max_retries=0,
        )

    async def handler(body: bytes) -> None:
        await handle_notification_message(
            body,
            session_factory,
            object(),
            service_factory=service_factory,
        )

    try:
        for _ in range(2):
            await publisher.publish(event)
            message = await queue.get(timeout=5, fail=True)
            await handle_delivery(message, handler)

        async with session_factory() as session:
            notifications = (
                await session.scalars(
                    select(Notification).where(Notification.event_id == event.event_id)
                )
            ).all()
            assert len(notifications) == len(DELIVERY_ORDER)
            assert {row.channel for row in notifications} == set(DELIVERY_ORDER)
            assert {row.status for row in notifications} == {NotificationStatus.SENT}
            await session.execute(
                delete(Notification).where(Notification.event_id == event.event_id)
            )
            await session.commit()
        assert all(sender.calls == 1 for sender in senders.values())
    finally:
        await publisher.close()
        await queue.delete(if_unused=False, if_empty=False)
        await exchange.delete(if_unused=False)
        await channel.close()


async def test_notification_repository_ignores_duplicate_event_channel(
    session_factory,
) -> None:
    event_id = uuid4()
    user_id = uuid4()
    payment_id = uuid4()
    async with session_factory() as session:
        repository = SqlNotificationRepository(session)
        first = await repository.add_if_absent(
            event_id=event_id,
            user_id=user_id,
            payment_id=payment_id,
            channel=NotificationChannel.SMS,
            template="payment_completed",
        )
        duplicate = await repository.add_if_absent(
            event_id=event_id,
            user_id=user_id,
            payment_id=payment_id,
            channel=NotificationChannel.SMS,
            template="payment_completed",
        )
        assert first is not None
        assert duplicate is None
        await session.commit()

    async with session_factory() as session:
        await session.execute(delete(Notification).where(Notification.event_id == event_id))
        await session.commit()


async def _get_dead_letter_message(dead_letter_queue):
    deadline = time.monotonic() + 5
    last_empty = None
    while True:
        try:
            return await dead_letter_queue.get(timeout=1, fail=True)
        except aio_pika.exceptions.QueueEmpty as exc:
            last_empty = exc
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(
                    "message was not dead-lettered within 5 s"
                ) from last_empty
            await asyncio.sleep(min(0.15, remaining))


async def test_malformed_message_is_dead_lettered_without_redelivery(
    rabbit_connection,
) -> None:
    channel = await rabbit_connection.channel()
    dlx = await channel.declare_exchange(
        "paylink.events.dlx",
        ExchangeType.FANOUT,
        durable=True,
    )
    dead_letter_queue = await channel.declare_queue(
        "paylink.dead_letter",
        durable=True,
    )
    await dead_letter_queue.bind(dlx)
    await dead_letter_queue.purge()

    exchange_name = f"test.paylink.{uuid4().hex}"
    event_channel, exchange, queue = await _declare_test_queue(
        rabbit_connection,
        exchange_name,
        "payment.*",
        dead_letter=True,
    )
    try:
        await exchange.publish(
            aio_pika.Message(
                body=b"{malformed",
                content_type="application/json",
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            ),
            routing_key="payment.completed",
            mandatory=True,
        )
        message = await queue.get(timeout=5, fail=True)

        async def handler(body: bytes) -> None:
            deserialize_event(body)

        await handle_delivery(message, handler)
        dead_lettered = await _get_dead_letter_message(dead_letter_queue)
        assert dead_lettered.body == b"{malformed"
        assert dead_lettered.redelivered is False
        await dead_lettered.ack()
    finally:
        await dead_letter_queue.purge()
        await queue.delete(if_unused=False, if_empty=False)
        await exchange.delete(if_unused=False)
        await event_channel.close()
        await channel.close()


async def test_reconciliation_request_runs_with_seeded_postgres_payment(
    rabbit_connection,
    session_factory,
) -> None:
    token = uuid4().hex
    biller_code = f"TEST{token[:12].upper()}"
    reference = f"PL-TEST-{token[:12]}"
    transaction_id = f"TX-{token[:12]}"
    day = date(2026, 12, 16)
    exchange_name = f"test.paylink.{uuid4().hex}"
    channel, exchange, queue = await _declare_test_queue(
        rabbit_connection,
        exchange_name,
        "reconciliation.requested",
        dead_letter=True,
    )
    publisher = await RabbitMqEventPublisher.connect(
        os.environ["RABBITMQ_URL"],
        exchange_name=exchange_name,
    )
    source = _SettlementSource(
        "biller_code,biller_transaction_id,reference,amount,status,paid_at\n"
        f"{biller_code},{transaction_id},{reference},100.00,PAID,"
        f"{day.isoformat()}T09:30:00Z\n"
    )

    async with session_factory() as session:
        user = User(
            full_name="Broker Integration",
            phone=f"015{token[:8]}",
            email=f"broker-{token[:12]}@example.org",
            password_hash="not-used",
        )
        biller = BillerModel(
            code=biller_code,
            name="Broker Integration Biller",
            protocol="REST",
        )
        session.add_all([user, biller])
        await session.flush()
        service = BillerServiceModel(
            biller_id=biller.id,
            name="Integration service",
            min_amount=Money("1.00"),
            max_amount=Money("10000.00"),
        )
        session.add(service)
        await session.flush()
        payment = Payment(
            reference=reference,
            idempotency_key=f"broker-{token}",
            customer_id=user.id,
            service_id=service.id,
            bill_reference=f"BILL-{token}",
            amount=Money("100.00"),
            total_amount=Money("100.00"),
            state=PaymentStatus.COMPLETED,
            biller_transaction_id=transaction_id,
            created_at=datetime.combine(day, datetime.min.time(), tzinfo=UTC),
        )
        session.add(payment)
        await session.commit()

    async def handler(body: bytes) -> None:
        await handle_reconciliation_message(body, session_factory, source)

    try:
        await publisher.publish_json(
            "reconciliation.requested",
            {"biller_code": biller_code, "day": day.isoformat()},
        )
        message = await queue.get(timeout=5, fail=True)
        await handle_delivery(message, handler)

        async with session_factory() as session:
            report = await session.scalar(
                select(ReconciliationReportRecord).where(
                    ReconciliationReportRecord.biller_code == biller_code,
                    ReconciliationReportRecord.report_date == day,
                )
            )
            assert report is not None
            assert report.matched_count == 1
            assert report.difference_count == 0
            await session.execute(
                delete(ReconciliationReportRecord).where(
                    ReconciliationReportRecord.id == report.id
                )
            )
            await session.execute(delete(Payment).where(Payment.reference == reference))
            await session.execute(
                delete(BillerServiceModel).where(BillerServiceModel.id == service.id)
            )
            await session.execute(delete(BillerModel).where(BillerModel.id == biller.id))
            await session.execute(delete(User).where(User.id == user.id))
            await session.commit()
        assert source.calls == [(biller_code, day)]
    finally:
        await publisher.close()
        await queue.delete(if_unused=False, if_empty=False)
        await exchange.delete(if_unused=False)
        await channel.close()
