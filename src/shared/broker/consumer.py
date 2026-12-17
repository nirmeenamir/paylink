from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from enum import StrEnum

from aio_pika.abc import AbstractChannel, AbstractIncomingMessage
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError

from src.shared.broker.serialization import DeserializationError

logger = logging.getLogger("paylink.broker.consumer")

MessageHandler = Callable[[bytes], Awaitable[None]]


class MessageAction(StrEnum):
    ACK = "ack"
    REJECT = "reject"
    REQUEUE = "requeue"


async def decide_message(
    body: bytes,
    handler: MessageHandler,
    *,
    retry_delay: float = 0.25,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> MessageAction:
    try:
        await handler(body)
    except (DeserializationError, ValidationError) as exc:
        logger.warning(
            "Broker message rejected exception_type=%s",
            type(exc).__name__,
        )
        return MessageAction.REJECT
    except DBAPIError as exc:
        logger.warning(
            "Broker handler hit transient database error exception_type=%s",
            type(exc).__name__,
        )
        await sleep(retry_delay)
        return MessageAction.REQUEUE
    except Exception as exc:
        logger.warning(
            "Broker handler failed exception_type=%s; rejecting",
            type(exc).__name__,
        )
        return MessageAction.REJECT
    return MessageAction.ACK


async def handle_delivery(
    message: AbstractIncomingMessage,
    handler: MessageHandler,
    *,
    retry_delay: float = 0.25,
) -> MessageAction:
    action = await decide_message(
        message.body,
        handler,
        retry_delay=retry_delay,
    )
    if action is MessageAction.ACK:
        await message.ack()
    elif action is MessageAction.REQUEUE:
        logger.warning("Broker handler hit a transient database error; requeueing")
        await message.nack(requeue=True)
    else:
        logger.warning("Broker handler rejected a message")
        await message.reject(requeue=False)
    return action


async def consume_queue(
    channel: AbstractChannel,
    queue_name: str,
    handler: MessageHandler,
    *,
    prefetch_count: int,
) -> None:
    await channel.set_qos(prefetch_count=prefetch_count)
    queue = await channel.get_queue(queue_name)
    async with queue.iterator() as iterator:
        async for message in iterator:
            await handle_delivery(message, handler)


__all__ = [
    "MessageAction",
    "consume_queue",
    "decide_message",
    "handle_delivery",
]
