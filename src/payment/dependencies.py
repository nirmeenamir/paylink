from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request

from src.payment.ports.biller import BillerAdapterProvider
from src.shared.broker.publisher import RabbitMqEventPublisher
from src.shared.events import EventPublisher


def get_biller_provider(request: Request) -> BillerAdapterProvider:
    return request.app.state.biller_provider


async def get_event_publisher(request: Request) -> AsyncIterator[EventPublisher]:
    state = request.app.state
    lock = getattr(state, "payment_event_publisher_lock", None)
    if lock is None:
        lock = asyncio.Lock()
        state.payment_event_publisher_lock = lock
    async with lock:
        publisher = getattr(state, "payment_event_publisher", None)
        if publisher is None:
            publisher = await RabbitMqEventPublisher.connect()
            state.payment_event_publisher = publisher
            request.app.router.on_shutdown.append(publisher.close)
    yield publisher


BillerProviderDep = Annotated[
    BillerAdapterProvider,
    Depends(get_biller_provider),
]

EventPublisherDep = Annotated[
    EventPublisher,
    Depends(get_event_publisher),
]

__all__ = [
    "BillerProviderDep",
    "EventPublisherDep",
    "get_biller_provider",
    "get_event_publisher",
]
