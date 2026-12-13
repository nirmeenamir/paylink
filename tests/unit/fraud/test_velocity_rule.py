"""VelocityRule: more than 5 payments in 60 seconds blocks the account for 10 minutes."""

from __future__ import annotations

from datetime import timedelta

import pytest
from src.fraud.domain.models import FraudRequest
from src.fraud.domain.velocity import VelocityRule

from src.core.config import FraudSettings
from src.shared.money import Money
from tests.fakes.clock import FakeClock
from tests.fakes.fraud_ports import FakeAccountDirectory, FakePaymentHistory

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def history(clock: FakeClock) -> FakePaymentHistory:
    return FakePaymentHistory(clock)


@pytest.fixture
def accounts() -> FakeAccountDirectory:
    return FakeAccountDirectory()


@pytest.fixture
def rule(history, accounts, clock) -> VelocityRule:
    settings = FraudSettings()
    return VelocityRule(
        history=history,
        accounts=accounts,
        clock=clock,
        max_payments=settings.velocity_max_payments,
        window_seconds=settings.velocity_window_seconds,
        block_minutes=settings.velocity_block_minutes,
    )


def request(user: str = "sara") -> FraudRequest:
    return FraudRequest(user_id=user, amount=Money("10"), verification_level="basic")


def pay(history: FakePaymentHistory, times: int, user: str = "sara") -> None:
    for _ in range(times):
        history.record(user, Money("10"))


async def test_first_payment_passes(rule):
    assert (await rule.handle(request())).passed is True


async def test_fifth_payment_in_a_minute_is_still_allowed(rule, history):
    pay(history, 4)
    assert (await rule.handle(request())).passed is True


async def test_sixth_payment_in_a_minute_is_rejected(rule, history):
    pay(history, 5)
    result = await rule.handle(request())
    assert result.passed is False
    assert result.code == "VELOCITY_EXCEEDED"


async def test_rejection_blocks_the_account_for_ten_minutes(rule, history, accounts, clock):
    pay(history, 5)
    await rule.handle(request())
    assert accounts.blocked_until("sara") == clock.now() + timedelta(minutes=10)


async def test_allowed_payment_does_not_block_the_account(rule, history, accounts):
    pay(history, 4)
    await rule.handle(request())
    assert accounts.blocked_until("sara") is None


async def test_old_payments_do_not_count(rule, history, clock):
    pay(history, 5)
    clock.advance(seconds=61)
    assert (await rule.handle(request())).passed is True


async def test_other_customers_payments_do_not_count(rule, history):
    pay(history, 5, user="omar")
    assert (await rule.handle(request("sara"))).passed is True


async def test_default_config_is_5_payments_in_60_seconds_block_10_minutes():
    settings = FraudSettings()
    assert settings.velocity_max_payments == 5
    assert settings.velocity_window_seconds == 60
    assert settings.velocity_block_minutes == 10
