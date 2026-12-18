from __future__ import annotations

import os
from datetime import UTC, datetime
from uuid import uuid4

import aio_pika
import pytest
from fastapi import FastAPI
from starlette.requests import Request

from src.payment.dependencies import get_event_publisher
from src.payment.events import PaymentCompleted
from src.shared.broker.serialization import deserialize_event
from src.shared.broker.topology import EVENTS_EXCHANGE, declare_topology
from src.shared.money import Money

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not os.getenv("RABBITMQ_URL"),
        reason="RABBITMQ_URL is required",
    ),
]


async def test_default_payment_publisher_uses_rabbitmq() -> None:
    connection = await aio_pika.connect_robust(os.environ["RABBITMQ_URL"])
    channel = await connection.channel()
    await declare_topology(channel)
    exchange = await channel.get_exchange(EVENTS_EXCHANGE)
    queue = await channel.declare_queue(
        f"test.payment-publisher.{uuid4().hex}",
        exclusive=True,
        auto_delete=True,
    )
    await queue.bind(exchange, routing_key="payment.completed")
    app = FastAPI()
    request = Request(
        {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/payments",
            "raw_path": b"/api/payments",
            "query_string": b"",
            "headers": [],
            "server": ("test", 80),
            "client": ("test", 1),
            "app": app,
        }
    )
    event = PaymentCompleted(
        event_id=uuid4(),
        occurred_at=datetime.now(UTC),
        payment_id=uuid4(),
        reference=f"PL-TEST-{uuid4().hex[:12]}",
        customer_id=uuid4(),
        customer_phone="01000000000",
        customer_email="test@example.invalid",
        biller_code="ELECTROCO",
        amount=Money("100.00"),
        fee_amount=Money("2.50"),
        total=Money("102.50"),
    )

    try:
        async with app.router.lifespan_context(app):
            dependency = get_event_publisher(request)
            publisher = await anext(dependency)
            try:
                await publisher.publish(event)
            finally:
                await dependency.aclose()
            message = await queue.get(timeout=5, fail=True)
            assert isinstance(deserialize_event(message.body), PaymentCompleted)
            await message.ack()
    finally:
        await queue.delete(if_unused=False, if_empty=False)
        await channel.close()
        await connection.close()
