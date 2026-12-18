from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.exc import DBAPIError

from src.notifications.models import NotificationStatus
from src.notifications.service import DELIVERY_ORDER, NotificationService
from src.payment.events import PaymentCompleted
from src.shared.broker.consumer import MessageAction, decide_message
from src.shared.broker.serialization import serialize_event
from src.shared.money import Money
from src.workers.notifications import notification_message_action
from src.workers.reconciliation import reconciliation_message_action
from tests.fakes.notifications import (
    FakeSleep,
    InMemoryNotificationRepository,
    ScriptedSender,
)

pytestmark = pytest.mark.unit


class _Session:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class _SessionFactory:
    def __init__(self) -> None:
        self.sessions: list[_Session] = []

    def __call__(self) -> _Session:
        session = _Session()
        self.sessions.append(session)
        return session


class _RecordingSettlementAction:
    def __init__(self) -> None:
        self.requests: list[tuple[str, object]] = []

    async def __call__(self, biller_code: str, day: object) -> None:
        self.requests.append((biller_code, day))


class _Publisher:
    def __init__(self) -> None:
        self.messages: list[tuple[str, dict[str, str], str | None]] = []

    async def publish_json(
        self,
        routing_key: str,
        payload: dict[str, str],
        *,
        message_id: str | None = None,
    ) -> None:
        self.messages.append((routing_key, payload, message_id))


def _payment_event() -> PaymentCompleted:
    return PaymentCompleted(
        event_id=uuid4(),
        occurred_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        payment_id=uuid4(),
        reference="PL-EXAMPLE-001",
        customer_id=uuid4(),
        customer_phone="01012345678",
        customer_email="worker-test@example.com",
        biller_code="ELECTROCO",
        amount=Money("100.00"),
        fee_amount=Money("2.50"),
        total=Money("102.50"),
    )


def test_notification_message_is_acknowledged_and_duplicate_is_idempotent() -> None:
    async def scenario() -> None:
        repository = InMemoryNotificationRepository()
        senders = {
            channel: ScriptedSender(channel, [])
            for channel in DELIVERY_ORDER
        }
        service = NotificationService(
            repository=repository,
            senders=senders,
            sleep=FakeSleep(),
            max_retries=0,
        )
        factory = _SessionFactory()
        event = _payment_event()

        def service_factory(session: _Session, client: object) -> NotificationService:
            return service

        action = await notification_message_action(
            serialize_event(event),
            factory,
            object(),
            service_factory=service_factory,
        )
        duplicate_action = await notification_message_action(
            serialize_event(event),
            factory,
            object(),
            service_factory=service_factory,
        )

        assert action is MessageAction.ACK
        assert duplicate_action is MessageAction.ACK
        assert len(repository.rows) == len(DELIVERY_ORDER)
        assert {row.channel for row in repository.rows} == set(DELIVERY_ORDER)
        assert {row.status for row in repository.rows} == {NotificationStatus.SENT}
        assert len(factory.sessions) == 2
        assert all(session.commits == 1 for session in factory.sessions)

    asyncio.run(scenario())


def test_notification_bad_message_is_rejected() -> None:
    async def scenario() -> None:
        action = await notification_message_action(b"not-json", _SessionFactory(), object())
        assert action is MessageAction.REJECT

    asyncio.run(scenario())


def test_reconciliation_message_action_accepts_valid_request_and_rejects_bad_json() -> None:
    async def scenario() -> None:
        action_handler = _RecordingSettlementAction()
        session_factory = _SessionFactory()
        source = object()

        success = await reconciliation_message_action(
            b'{"biller_code":"ELECTROCO","day":"2026-12-16"}',
            session_factory,
            source,
            action=action_handler,
        )
        rejected = await reconciliation_message_action(
            b"{bad",
            session_factory,
            source,
            action=action_handler,
        )

        assert success is MessageAction.ACK
        assert rejected is MessageAction.REJECT
        assert len(action_handler.requests) == 1
        assert action_handler.requests[0][0] == "ELECTROCO"

    asyncio.run(scenario())


def test_transient_database_error_is_requeued_after_a_short_delay() -> None:
    async def scenario() -> None:
        delays: list[float] = []

        async def handler(payload: bytes) -> None:
            raise DBAPIError("statement", {}, RuntimeError("connection unavailable"))

        async def sleep(seconds: float) -> None:
            delays.append(seconds)

        action = await decide_message(b"payload", handler, sleep=sleep)

        assert action is MessageAction.REQUEUE
        assert delays == [0.25]

    asyncio.run(scenario())


def test_scheduler_emits_one_request_per_biller_for_previous_utc_day() -> None:
    async def scenario() -> None:
        now = datetime.fromisoformat("2026-12-17T01:15:00+02:00")
        # This local time is still 2026-12-16 in UTC, so the prior UTC day is Dec 15.
        from src.workers.reconciliation import (
            previous_utc_day,
            publish_reconciliation_requests,
            reconciliation_requests,
        )

        day = previous_utc_day(now)
        publisher = _Publisher()
        biller_codes = ["AQUACO", "ELECTROCO", "TOPUPNET"]

        requests = reconciliation_requests(biller_codes, day)
        await publish_reconciliation_requests(publisher, biller_codes, day)

        assert day.isoformat() == "2026-12-15"
        assert requests == [
            {"biller_code": code, "day": "2026-12-15"} for code in biller_codes
        ]
        assert len(publisher.messages) == 3
        assert {message[0] for message in publisher.messages} == {
            "reconciliation.requested"
        }
        assert [message[1] for message in publisher.messages] == requests

    asyncio.run(scenario())
