"""DailyLimitRule: basic accounts 5,000 EGP per day, verified 30,000 EGP (brief 2.6)."""

from __future__ import annotations

import pytest
from src.fraud.domain.daily_limit import DailyLimitRule
from src.fraud.domain.models import FraudRequest

from src.shared.money import Money
from tests.fakes.clock import FakeClock
from tests.fakes.fraud_ports import FakeLimits, FakePaymentHistory

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def history(clock: FakeClock) -> FakePaymentHistory:
    return FakePaymentHistory(clock)


@pytest.fixture
def rule(history: FakePaymentHistory, clock: FakeClock) -> DailyLimitRule:
    return DailyLimitRule(history=history, limits=FakeLimits(), clock=clock)


def request(amount: str, level: str = "basic", user: str = "sara") -> FraudRequest:
    return FraudRequest(user_id=user, amount=Money(amount), verification_level=level)


async def test_first_payment_under_the_limit_passes(rule):
    assert (await rule.handle(request("350"))).passed is True


async def test_total_under_the_limit_passes(rule, history):
    history.record("sara", Money("1000"))
    assert (await rule.handle(request("500"))).passed is True


async def test_reaching_exactly_the_limit_passes(rule, history):
    history.record("sara", Money("4500"))
    assert (await rule.handle(request("500"))).passed is True


async def test_going_one_piaster_over_the_limit_is_rejected(rule, history):
    history.record("sara", Money("4500"))
    result = await rule.handle(request("500.01"))
    assert result.passed is False
    assert result.code == "DAILY_LIMIT_EXCEEDED"


async def test_rejection_reason_tells_the_limit(rule, history):
    history.record("sara", Money("4900"))
    result = await rule.handle(request("200"))
    assert "5000.00" in result.reason


async def test_verified_account_has_a_higher_limit(rule, history):
    history.record("sara", Money("20000"))
    assert (await rule.handle(request("9000", level="verified"))).passed is True


async def test_verified_account_is_rejected_above_30000(rule, history):
    history.record("sara", Money("29000"))
    result = await rule.handle(request("1500", level="verified"))
    assert result.passed is False
    assert "30000.00" in result.reason


async def test_other_customers_payments_do_not_count(rule, history):
    history.record("omar", Money("4900"))
    assert (await rule.handle(request("500", user="sara"))).passed is True


async def test_yesterdays_payments_do_not_count(rule, history, clock):
    history.record("sara", Money("4900"))
    clock.advance(days=1)
    assert (await rule.handle(request("500"))).passed is True
