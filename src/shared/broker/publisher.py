from __future__ import annotations

import json
from uuid import uuid4

import aio_pika
from aio_pika import DeliveryMode
from aio_pika.abc import AbstractRobustConnection, AbstractRobustExchange

from src.payment.events import PaymentCompleted, PaymentFailed, PaymentUnknown
from src.shared.broker.config import get_broker_settings
from src.shared.broker.serialization import serialize_event
from src.shared.broker.topology import EVENTS_EXCHANGE, declare_topology
from src.shared.events import DomainEvent, EventPublisher

_ROUTING_KEYS = {
    PaymentCompleted: "payment.completed",
    PaymentFailed: "payment.failed",
    PaymentUnknown: "payment.unknown",
}


class RabbitMqEventPublisher(EventPublisher):
    def __init__(
        self,
        connection: AbstractRobustConnection,
        exchange: AbstractRobustExchange,
    ) -> None:
        self._connection = connection
        self._exchange = exchange

    @classmethod
    async def connect(
        cls,
        url: str | None = None,
        *,
        exchange_name: str = EVENTS_EXCHANGE,
    ) -> RabbitMqEventPublisher:
        connection = await aio_pika.connect_robust(
            url or get_broker_settings().rabbitmq_url
        )
        try:
            channel = await connection.channel(publisher_confirms=True)
            if exchange_name == EVENTS_EXCHANGE:
                await declare_topology(channel)
                exchange = await channel.get_exchange(exchange_name)
            else:
                exchange = await channel.declare_exchange(
                    exchange_name,
                    aio_pika.ExchangeType.TOPIC,
                    durable=True,
                )
        except Exception:
            await connection.close()
            raise
        return cls(connection, exchange)

    async def publish(self, event: DomainEvent) -> None:
        event_type = type(event)
        routing_key = _ROUTING_KEYS.get(event_type)
        if routing_key is None:
            raise ValueError(f"Unsupported event type: {event_type.__name__}")
        await self._publish(
            routing_key,
            serialize_event(event),
            message_id=str(event.event_id),
        )

    async def publish_json(
        self,
        routing_key: str,
        payload: dict[str, object],
        *,
        message_id: str | None = None,
    ) -> None:
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode(
            "utf-8"
        )
        await self._publish(
            routing_key,
            body,
            message_id=message_id or str(uuid4()),
        )

    async def _publish(
        self,
        routing_key: str,
        body: bytes,
        *,
        message_id: str,
    ) -> None:
        await self._exchange.publish(
            aio_pika.Message(
                body=body,
                content_type="application/json",
                delivery_mode=DeliveryMode.PERSISTENT,
                message_id=message_id,
            ),
            routing_key=routing_key,
            mandatory=True,
        )

    async def close(self) -> None:
        await self._connection.close()


__all__ = ["RabbitMqEventPublisher"]
