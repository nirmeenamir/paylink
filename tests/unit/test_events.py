from __future__ import annotations

import asyncio
import logging
from dataclasses import FrozenInstanceError, dataclass
from datetime import UTC
from uuid import UUID, uuid4

import pytest

from src.shared.events import DomainEvent, InMemoryEventPublisher

pytestmark = pytest.mark.unit


@dataclass(frozen=True, slots=True, kw_only=True)
class SampleEvent(DomainEvent):
    value: str


@dataclass(frozen=True, slots=True, kw_only=True)
class OtherEvent(DomainEvent):
    value: str


def test_base_event_defaults():
    event = DomainEvent()

    assert isinstance(event.event_id, UUID)
    assert event.occurred_at.tzinfo == UTC


def test_event_is_immutable():
    event = DomainEvent()

    with pytest.raises(FrozenInstanceError):
        event.event_id = uuid4()


def test_subclass_adds_payload():
    event = SampleEvent(value="payload")

    assert isinstance(event, DomainEvent)
    assert event.value == "payload"
    assert isinstance(event.event_id, UUID)


def test_dispatches_to_exact_event_type():
    async def run():
        publisher = InMemoryEventPublisher()
        received = []

        async def handler(event):
            received.append(event)

        publisher.subscribe(SampleEvent, handler)
        event = SampleEvent(value="one")
        await publisher.publish(event)
        return received, event

    received, event = asyncio.run(run())

    assert received == [event]


def test_does_not_dispatch_to_unrelated_event_type():
    async def run():
        publisher = InMemoryEventPublisher()
        received = []

        async def handler(event):
            received.append(event)

        publisher.subscribe(OtherEvent, handler)
        await publisher.publish(SampleEvent(value="one"))
        return received

    assert asyncio.run(run()) == []


def test_dispatches_to_base_event_type():
    async def run():
        publisher = InMemoryEventPublisher()
        received = []

        async def handler(event):
            received.append(event)

        publisher.subscribe(DomainEvent, handler)
        event = SampleEvent(value="one")
        await publisher.publish(event)
        return received, event

    received, event = asyncio.run(run())

    assert received == [event]


def test_handlers_run_in_subscription_order():
    async def run():
        publisher = InMemoryEventPublisher()
        calls = []

        async def first(event):
            calls.append("first")

        async def second(event):
            calls.append("second")

        publisher.subscribe(SampleEvent, first)
        publisher.subscribe(SampleEvent, second)
        await publisher.publish(SampleEvent(value="one"))
        return calls

    assert asyncio.run(run()) == ["first", "second"]


def test_publish_without_subscribers_does_nothing():
    async def run():
        publisher = InMemoryEventPublisher()
        await publisher.publish(SampleEvent(value="one"))

    asyncio.run(run())


def test_handler_failure_is_logged_and_isolated(caplog):
    async def run():
        publisher = InMemoryEventPublisher()
        received = []

        async def broken(event):
            raise RuntimeError("handler exploded")

        async def healthy(event):
            received.append(event)

        publisher.subscribe(SampleEvent, broken)
        publisher.subscribe(SampleEvent, healthy)
        event = SampleEvent(value="one")
        await publisher.publish(event)
        return received, event

    with caplog.at_level(logging.ERROR, logger="src.shared.events"):
        received, event = asyncio.run(run())

    assert received == [event]
    assert "handler exploded" in caplog.text


def test_subscription_during_dispatch_applies_to_next_publish():
    async def run():
        publisher = InMemoryEventPublisher()
        calls = []
        subscribed = False

        async def late(event):
            calls.append("late")

        async def first(event):
            nonlocal subscribed
            calls.append("first")
            if not subscribed:
                publisher.subscribe(SampleEvent, late)
                subscribed = True

        publisher.subscribe(SampleEvent, first)
        event = SampleEvent(value="one")
        await publisher.publish(event)
        after_first = list(calls)
        await publisher.publish(event)
        return after_first, calls

    after_first, calls = asyncio.run(run())

    assert after_first == ["first"]
    assert calls == ["first", "first", "late"]
