from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from src.payment.ports.biller import BillerAdapterProvider
from src.shared.events import EventPublisher, InMemoryEventPublisher

_publisher = InMemoryEventPublisher()


def get_biller_provider(request: Request) -> BillerAdapterProvider:
    return request.app.state.biller_provider


def get_event_publisher() -> EventPublisher:
    return _publisher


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
