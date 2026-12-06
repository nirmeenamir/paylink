from datetime import UTC, datetime, timedelta

import pytest

from tests.fakes.clock import FakeClock

pytestmark = pytest.mark.unit


def test_starts_at_default_time(clock):
    assert clock.now() == datetime(2026, 12, 7, 10, 0, tzinfo=UTC)


def test_advance_moves_time_forward(clock):
    start = clock.now()
    clock.advance(minutes=1)
    clock.advance(seconds=30)
    assert clock.now() - start == timedelta(seconds=90)


def test_cannot_go_backwards(clock):
    with pytest.raises(ValueError):
        clock.advance(seconds=-1)


def test_requires_timezone_aware_start():
    with pytest.raises(ValueError):
        FakeClock(datetime(2026, 12, 7, 10, 0))
