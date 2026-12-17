from __future__ import annotations

from aio_pika import ExchangeType
from aio_pika.abc import AbstractChannel

EVENTS_EXCHANGE = "paylink.events"
DEAD_LETTER_EXCHANGE = "paylink.events.dlx"
DEAD_LETTER_QUEUE = "paylink.dead_letter"
NOTIFICATIONS_QUEUE = "notifications.payment_events"
RECONCILIATION_QUEUE = "reconciliation.requests"


async def declare_topology(channel: AbstractChannel) -> None:
    events = await channel.declare_exchange(
        EVENTS_EXCHANGE,
        ExchangeType.TOPIC,
        durable=True,
    )
    dead_letter_exchange = await channel.declare_exchange(
        DEAD_LETTER_EXCHANGE,
        ExchangeType.FANOUT,
        durable=True,
    )
    dead_letter_queue = await channel.declare_queue(DEAD_LETTER_QUEUE, durable=True)
    await dead_letter_queue.bind(dead_letter_exchange)

    notifications = await channel.declare_queue(
        NOTIFICATIONS_QUEUE,
        durable=True,
        arguments={"x-dead-letter-exchange": DEAD_LETTER_EXCHANGE},
    )
    await notifications.bind(events, routing_key="payment.*")

    reconciliation = await channel.declare_queue(
        RECONCILIATION_QUEUE,
        durable=True,
        arguments={"x-dead-letter-exchange": DEAD_LETTER_EXCHANGE},
    )
    await reconciliation.bind(events, routing_key="reconciliation.requested")


__all__ = [
    "DEAD_LETTER_EXCHANGE",
    "DEAD_LETTER_QUEUE",
    "EVENTS_EXCHANGE",
    "NOTIFICATIONS_QUEUE",
    "RECONCILIATION_QUEUE",
    "declare_topology",
]
