from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID, uuid4

from src.notifications.models import NotificationChannel, NotificationStatus
from src.notifications.senders import Recipient
from src.notifications.templates import RenderedMessage


@dataclass(slots=True)
class NotificationRow:
    id: UUID
    event_id: UUID
    user_id: UUID
    payment_id: UUID
    channel: NotificationChannel
    template: str
    status: NotificationStatus = NotificationStatus.PENDING
    attempts: int = 0


class InMemoryNotificationRepository:
    def __init__(
        self,
        fail_add_for: set[NotificationChannel] | None = None,
    ) -> None:
        self.fail_add_for = set(fail_add_for or ())
        self.rows: list[NotificationRow] = []

    def add_if_absent(
        self,
        *,
        event_id: UUID,
        user_id: UUID,
        payment_id: UUID,
        channel: NotificationChannel,
        template: str,
    ) -> UUID | None:
        if channel in self.fail_add_for:
            raise RuntimeError("boom")
        if any(row.event_id == event_id and row.channel is channel for row in self.rows):
            return None

        notification_id = uuid4()
        self.rows.append(
            NotificationRow(
                id=notification_id,
                event_id=event_id,
                user_id=user_id,
                payment_id=payment_id,
                channel=channel,
                template=template,
            )
        )
        return notification_id

    def record_attempt(self, notification_id: UUID) -> None:
        self._row_for_id(notification_id).attempts += 1

    def set_status(
        self,
        notification_id: UUID,
        status: NotificationStatus,
    ) -> None:
        self._row_for_id(notification_id).status = status

    def row_for(self, channel: NotificationChannel) -> NotificationRow | None:
        return next((row for row in self.rows if row.channel is channel), None)

    def _row_for_id(self, notification_id: UUID) -> NotificationRow:
        return next(row for row in self.rows if row.id == notification_id)


class ScriptedSender:
    def __init__(
        self,
        channel: NotificationChannel,
        outcomes: list[Exception | None],
    ) -> None:
        self.channel = channel
        self.outcomes = list(outcomes)
        self.calls: list[tuple[Recipient, RenderedMessage, str]] = []

    async def send(
        self,
        recipient: Recipient,
        message: RenderedMessage,
        reference: str,
    ) -> None:
        self.calls.append((recipient, message, reference))
        if self.outcomes:
            outcome = self.outcomes.pop(0)
            if outcome is not None:
                raise outcome


class FakeSleep:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)
