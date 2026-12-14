from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, Enum, Index, SmallInteger, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base


class NotificationChannel(StrEnum):
    SMS = "SMS"
    EMAIL = "EMAIL"
    PUSH = "PUSH"


class NotificationStatus(StrEnum):
    PENDING = "PENDING"
    SENT = "SENT"
    UNDELIVERED = "UNDELIVERED"


def _enum_values(enum_cls: type[StrEnum]) -> list[str]:
    return [member.value for member in enum_cls]


class Notification(Base):
    # user_id and payment_id have no foreign key until identity.users and payments exist
    # (same as audit_logs.actor_id); event_id + channel is unique so a duplicate event
    # never creates a second notification (ADR-002, at-least-once delivery).
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint(
            "event_id",
            "channel",
            name="uq_notifications_event_channel",
        ),
        Index("ix_notifications_user_id", "user_id"),
        Index("ix_notifications_payment_id", "payment_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    payment_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    event_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    channel: Mapped[NotificationChannel] = mapped_column(
        Enum(
            NotificationChannel,
            native_enum=False,
            length=16,
            create_constraint=True,
            values_callable=_enum_values,
            name="notification_channel",
        ),
        nullable=False,
    )
    template: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[NotificationStatus] = mapped_column(
        Enum(
            NotificationStatus,
            native_enum=False,
            length=16,
            create_constraint=True,
            values_callable=_enum_values,
            name="notification_status",
        ),
        nullable=False,
        default=NotificationStatus.PENDING,
        server_default="PENDING",
    )
    attempts: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        default=0,
        server_default="0",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
