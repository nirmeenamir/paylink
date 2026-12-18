from __future__ import annotations

from uuid import UUID

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.notifications.models import Notification, NotificationChannel, NotificationStatus


class SqlNotificationRepository:
    """Persists notification records without committing the caller's transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_if_absent(
        self,
        *,
        event_id: UUID,
        user_id: UUID,
        payment_id: UUID,
        channel: NotificationChannel,
        template: str,
    ) -> UUID | None:
        statement = (
            insert(Notification)
            .values(
                event_id=event_id,
                user_id=user_id,
                payment_id=payment_id,
                channel=channel,
                template=template,
            )
            .on_conflict_do_nothing(constraint="uq_notifications_event_channel")
            .returning(Notification.id)
        )
        result = await self._session.execute(statement)
        await self._session.flush()
        return result.scalar_one_or_none()

    async def record_attempt(self, notification_id: UUID) -> None:
        await self._session.execute(
            update(Notification)
            .where(Notification.id == notification_id)
            .values(attempts=Notification.attempts + 1)
        )
        await self._session.flush()

    async def set_status(
        self,
        notification_id: UUID,
        status: NotificationStatus,
    ) -> None:
        await self._session.execute(
            update(Notification)
            .where(Notification.id == notification_id)
            .values(status=status)
        )
        await self._session.flush()


__all__ = ["SqlNotificationRepository"]
