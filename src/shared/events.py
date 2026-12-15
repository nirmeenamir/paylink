"""In-process domain event publisher.

Publish events only after the database transaction commits. The publisher does
not persist or retry events, and audit logging must remain a direct
transactional call rather than an event handler.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol
from uuid import UUID, uuid4

from src.core.clock import SystemClock

logger = logging.getLogger(__name__)

_clock = SystemClock()


@dataclass(frozen=True, slots=True, kw_only=True)
class DomainEvent:
    event_id: UUID = field(default_factory=uuid4)
    occurred_at: datetime = field(default_factory=_clock.now)


EventHandler = Callable[[DomainEvent], Awaitable[None]]


class EventPublisher(Protocol):
    async def publish(self, event: DomainEvent) -> None: ...


class InMemoryEventPublisher:
    def __init__(self) -> None:
        self._subscriptions: list[tuple[type[DomainEvent], EventHandler]] = []

    def subscribe(
        self,
        event_type: type[DomainEvent],
        handler: EventHandler,
    ) -> None:
        self._subscriptions.append((event_type, handler))

    async def publish(self, event: DomainEvent) -> None:
        for event_type, handler in list(self._subscriptions):
            if not isinstance(event, event_type):
                continue
            try:
                await handler(event)
            except Exception:
                logger.exception(
                    "Event handler %r failed for %s",
                    handler,
                    type(event).__name__,
                )
