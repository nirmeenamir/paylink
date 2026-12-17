from __future__ import annotations

import asyncio
import logging
import signal
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

import httpx2 as httpx
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import AsyncSessionLocal
from src.notifications.config import get_sender_settings
from src.notifications.repository import SqlNotificationRepository
from src.notifications.senders import build_senders
from src.notifications.service import NotificationService
from src.payment.events import PaymentEvent
from src.shared.broker.config import get_broker_settings
from src.shared.broker.connection import connect_with_retry
from src.shared.broker.consumer import MessageAction, consume_queue, decide_message
from src.shared.broker.serialization import deserialize_event
from src.shared.broker.topology import NOTIFICATIONS_QUEUE

logger = logging.getLogger("paylink.workers.notifications")
SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
ServiceFactory = Callable[
    [AsyncSession, httpx.AsyncClient],
    NotificationService,
]


def build_notification_service(
    session: AsyncSession,
    client: httpx.AsyncClient,
) -> NotificationService:
    return NotificationService(
        repository=SqlNotificationRepository(session),
        senders=build_senders(client, get_sender_settings()),
        sleep=asyncio.sleep,
    )


async def process_notification_event(
    event: PaymentEvent,
    session_factory: SessionFactory,
    client: httpx.AsyncClient,
    *,
    service_factory: ServiceFactory = build_notification_service,
) -> None:
    async with session_factory() as session:
        try:
            await service_factory(session, client).handle(event)
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def handle_notification_message(
    body: bytes,
    session_factory: SessionFactory,
    client: httpx.AsyncClient,
    *,
    service_factory: ServiceFactory = build_notification_service,
) -> None:
    event = deserialize_event(body)
    logger.info(
        "Processing payment event type=%s reference=%s",
        type(event).__name__,
        event.reference,
    )
    await process_notification_event(
        event,
        session_factory,
        client,
        service_factory=service_factory,
    )


async def notification_message_action(
    body: bytes,
    session_factory: SessionFactory,
    client: httpx.AsyncClient,
    *,
    service_factory: ServiceFactory = build_notification_service,
) -> MessageAction:
    async def handler(payload: bytes) -> None:
        await handle_notification_message(
            payload,
            session_factory,
            client,
            service_factory=service_factory,
        )

    return await decide_message(body, handler)


def _install_shutdown_signals(stop: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for stop_signal in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(stop_signal, stop.set)
        except NotImplementedError:
            signal.signal(stop_signal, lambda *_: loop.call_soon_threadsafe(stop.set))


async def run_worker() -> None:
    stop = asyncio.Event()
    _install_shutdown_signals(stop)
    settings = get_broker_settings()
    connection, channel = await connect_with_retry(settings.rabbitmq_url)
    consumer: asyncio.Task[None] | None = None
    try:
        async with httpx.AsyncClient() as client:
            consumer = asyncio.create_task(
                consume_queue(
                    channel,
                    NOTIFICATIONS_QUEUE,
                    lambda body: handle_notification_message(
                        body,
                        AsyncSessionLocal,
                        client,
                    ),
                    prefetch_count=settings.rabbitmq_prefetch_count,
                )
            )
            await stop.wait()
    finally:
        if consumer is not None:
            consumer.cancel()
            await asyncio.gather(consumer, return_exceptions=True)
        await channel.close()
        await connection.close()


def main() -> None:
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
