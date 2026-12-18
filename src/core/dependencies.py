from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import Depends

from src.biller_integration.factory import build_default_factory
from src.payment.ports.biller import BillerAdapterProvider
from src.shared.events import EventPublisher, InMemoryEventPublisher

_publisher = InMemoryEventPublisher()


@lru_cache
def get_biller_provider() -> BillerAdapterProvider:
    return build_default_factory()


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
