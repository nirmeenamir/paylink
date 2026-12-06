"""Test-only event publisher and payment event stubs.

``PaymentCompleted`` is the only payment event named in the design docs. It is
defined here until the payment module owns the real event contract.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from src.shared.events import DomainEvent, InMemoryEventPublisher
from src.shared.money import Money


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentCompleted(DomainEvent):
    payment_id: UUID
    reference: str
    total: Money


class RecordingEventPublisher(InMemoryEventPublisher):
    def __init__(self) -> None:
        super().__init__()
        self.published: list[DomainEvent] = []

    async def publish(self, event: DomainEvent) -> None:
        self.published.append(event)
        await super().publish(event)

    def reset(self) -> None:
        self.published.clear()
