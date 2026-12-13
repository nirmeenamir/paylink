from __future__ import annotations

import uuid

import pytest
import sqlalchemy
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.core.database import Base
from src.core.model_registry import load_models
from src.notifications.models import (
    Notification,
    NotificationChannel,
    NotificationStatus,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def notification_engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine, tables=[Notification.__table__])
    try:
        yield engine
    finally:
        Notification.__table__.drop(engine)
        engine.dispose()


def test_notification_table_and_column_names(notification_engine):
    inspector = inspect(notification_engine)

    assert inspector.get_table_names() == ["notifications"]
    assert set(column["name"] for column in inspector.get_columns("notifications")) == {
        "id",
        "user_id",
        "payment_id",
        "event_id",
        "channel",
        "template",
        "status",
        "attempts",
        "created_at",
    }

    index_names = {index["name"] for index in inspector.get_indexes("notifications")}
    assert "ix_notifications_user_id" in index_names
    assert "ix_notifications_payment_id" in index_names


def test_notification_persists_defaults(notification_engine):
    user_id = uuid.uuid4()
    payment_id = uuid.uuid4()
    event_id = uuid.uuid4()

    with Session(notification_engine) as session:
        notification = Notification(
            user_id=user_id,
            payment_id=payment_id,
            event_id=event_id,
            channel=NotificationChannel.SMS,
            template="payment-complete",
        )
        session.add(notification)
        session.commit()

        assert notification.id is not None
        assert notification.status == NotificationStatus.PENDING
        assert notification.attempts == 0
        assert notification.created_at is not None


def test_duplicate_event_and_channel_is_rejected(notification_engine):
    event_id = uuid.uuid4()

    with Session(notification_engine) as session:
        session.add(
            Notification(
                user_id=uuid.uuid4(),
                payment_id=uuid.uuid4(),
                event_id=event_id,
                channel=NotificationChannel.EMAIL,
                template="payment-complete",
            )
        )
        session.commit()
        session.add(
            Notification(
                user_id=uuid.uuid4(),
                payment_id=uuid.uuid4(),
                event_id=event_id,
                channel=NotificationChannel.EMAIL,
                template="payment-complete",
            )
        )

        with pytest.raises(sqlalchemy.exc.IntegrityError):
            session.commit()


def test_event_channel_variations_are_accepted(notification_engine):
    event_id = uuid.uuid4()
    other_event_id = uuid.uuid4()

    with Session(notification_engine) as session:
        session.add_all(
            [
                Notification(
                    user_id=uuid.uuid4(),
                    payment_id=uuid.uuid4(),
                    event_id=event_id,
                    channel=NotificationChannel.SMS,
                    template="payment-complete",
                ),
                Notification(
                    user_id=uuid.uuid4(),
                    payment_id=uuid.uuid4(),
                    event_id=event_id,
                    channel=NotificationChannel.EMAIL,
                    template="payment-complete",
                ),
                Notification(
                    user_id=uuid.uuid4(),
                    payment_id=uuid.uuid4(),
                    event_id=other_event_id,
                    channel=NotificationChannel.SMS,
                    template="payment-complete",
                ),
            ]
        )
        session.commit()

        assert session.query(Notification).count() == 3


def test_enums_store_string_values(notification_engine):
    with Session(notification_engine) as session:
        notification = Notification(
            user_id=uuid.uuid4(),
            payment_id=uuid.uuid4(),
            event_id=uuid.uuid4(),
            channel=NotificationChannel.SMS,
            template="payment-complete",
            status=NotificationStatus.UNDELIVERED,
        )
        session.add(notification)
        session.add(
            Notification(
                user_id=uuid.uuid4(),
                payment_id=uuid.uuid4(),
                event_id=uuid.uuid4(),
                channel=NotificationChannel.EMAIL,
                template="payment-complete",
            )
        )
        session.commit()

        rows = session.execute(
            text("SELECT channel, status FROM notifications")
        ).all()

    assert set(rows) == {
        ("SMS", "UNDELIVERED"),
        ("EMAIL", "PENDING"),
    }


def test_enum_members_are_exact():
    assert list(NotificationChannel) == [
        NotificationChannel.SMS,
        NotificationChannel.EMAIL,
        NotificationChannel.PUSH,
    ]
    assert list(NotificationStatus) == [
        NotificationStatus.PENDING,
        NotificationStatus.SENT,
        NotificationStatus.UNDELIVERED,
    ]


def test_notification_is_registered_in_metadata():
    load_models()

    assert "notifications" in Base.metadata.tables
