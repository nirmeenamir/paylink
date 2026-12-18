from __future__ import annotations

import asyncio
import logging

import aio_pika
from aio_pika.abc import AbstractChannel, AbstractRobustConnection

from src.shared.broker.config import get_broker_settings
from src.shared.broker.publisher import RabbitMqEventPublisher
from src.shared.broker.topology import declare_topology

logger = logging.getLogger("paylink.broker.connection")


async def connect_with_retry(
    url: str | None = None,
) -> tuple[AbstractRobustConnection, AbstractChannel]:
    delay = 1.0
    broker_url = url or get_broker_settings().rabbitmq_url
    while True:
        connection: AbstractRobustConnection | None = None
        try:
            connection = await aio_pika.connect_robust(broker_url)
            channel = await connection.channel()
            await declare_topology(channel)
            return connection, channel
        except Exception:
            if connection is not None and not connection.is_closed:
                await connection.close()
            logger.warning("RabbitMQ unavailable; retrying in seconds=%s", delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30.0)


async def connect_publisher_with_retry(
    url: str | None = None,
) -> RabbitMqEventPublisher:
    delay = 1.0
    broker_url = url or get_broker_settings().rabbitmq_url
    while True:
        try:
            return await RabbitMqEventPublisher.connect(broker_url)
        except Exception:
            logger.warning("RabbitMQ publisher unavailable; retrying in seconds=%s", delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30.0)


__all__ = ["connect_publisher_with_retry", "connect_with_retry"]
