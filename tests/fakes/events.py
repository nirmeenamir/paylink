"""Test-only event publisher."""

from __future__ import annotations

from src.shared.events import DomainEvent, InMemoryEventPublisher


class RecordingEventPublisher(InMemoryEventPublisher):
    def __init__(self) -> None:
        super().__init__()
        self.published: list[DomainEvent] = []

    async def publish(self, event: DomainEvent) -> None:
        self.published.append(event)
        await super().publish(event)

    def reset(self) -> None:
        self.published.clear()
