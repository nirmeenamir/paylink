"""FraudChain: rules run one after another; the first failure stops the chain."""

from __future__ import annotations

import pytest

from src.core.config import FraudSettings
from src.fraud.domain.blocked_account import BlockedAccountRule
from src.fraud.domain.chain import FraudChain
from src.fraud.domain.daily_limit import DailyLimitRule
from src.fraud.domain.models import FraudRequest, FraudResult
from src.fraud.domain.rule import FraudRule
from src.fraud.domain.velocity import VelocityRule
from src.shared.money import Money
from tests.fakes.clock import FakeClock
from tests.fakes.fraud_ports import FakeAccountDirectory, FakeLimits, FakePaymentHistory

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


class SpyRule(FraudRule):
    """A rule that records when it was asked and answers with a fixed result."""

    def __init__(self, name: str, calls: list[str], result: FraudResult | None = None) -> None:
        super().__init__()
        self.name = name
        self.calls = calls
        self.result = result or FraudResult.ok()

    async def evaluate(self, request: FraudRequest) -> FraudResult:
        self.calls.append(self.name)
        return self.result


def request(amount: str = "10", user: str = "sara") -> FraudRequest:
    return FraudRequest(user_id=user, amount=Money(amount), verification_level="basic")


# ----------------------------------------------------------- chain behaviour
async def test_empty_chain_passes():
    assert (await FraudChain([]).check(request())).passed is True


async def test_all_rules_pass_and_run_in_order():
    calls: list[str] = []
    chain = FraudChain([SpyRule("a", calls), SpyRule("b", calls), SpyRule("c", calls)])
    result = await chain.check(request())
    assert result.passed is True
    assert calls == ["a", "b", "c"]


async def test_first_failure_stops_the_chain():
    calls: list[str] = []
    failure = FraudResult.rejected("SPY", "stopped here")
    chain = FraudChain(
        [SpyRule("a", calls), SpyRule("b", calls, failure), SpyRule("c", calls)]
    )
    result = await chain.check(request())
    assert result == failure
    assert calls == ["a", "b"]


async def test_chain_can_be_used_again_for_another_payment():
    calls: list[str] = []
    chain = FraudChain([SpyRule("a", calls), SpyRule("b", calls)])
    await chain.check(request())
    await chain.check(request())
    assert calls == ["a", "b", "a", "b"]


# ------------------------------------------------- the three real rules together
async def test_rapid_payments_block_the_account_for_ten_minutes():
    clock = FakeClock()
    history = FakePaymentHistory(clock)
    accounts = FakeAccountDirectory()
    settings = FraudSettings()
    chain = FraudChain(
        [
            DailyLimitRule(history=history, limits=FakeLimits(), clock=clock),
            VelocityRule(
                history=history,
                accounts=accounts,
                clock=clock,
                max_payments=settings.velocity_max_payments,
                window_seconds=settings.velocity_window_seconds,
                block_minutes=settings.velocity_block_minutes,
            ),
            BlockedAccountRule(accounts=accounts, clock=clock),
        ]
    )

    # five quick payments are fine
    for _ in range(5):
        assert (await chain.check(request())).passed is True
        history.record("sara", Money("10"))
        clock.advance(seconds=1)

    # the sixth within a minute is rejected and blocks the account
    sixth = await chain.check(request())
    assert sixth.passed is False
    assert sixth.code == "VELOCITY_EXCEEDED"

    # the account stays blocked for the next ten minutes
    clock.advance(minutes=5)
    seventh = await chain.check(request())
    assert seventh.passed is False
    assert seventh.code == "ACCOUNT_BLOCKED"

    # after the block ends, payments work again
    clock.advance(minutes=6)
    assert (await chain.check(request())).passed is True


async def test_daily_limit_failure_is_reported_by_the_chain():
    clock = FakeClock()
    history = FakePaymentHistory(clock)
    history.record("sara", Money("4900"))
    chain = FraudChain([DailyLimitRule(history=history, limits=FakeLimits(), clock=clock)])
    result = await chain.check(request("200"))
    assert result.passed is False
    assert result.code == "DAILY_LIMIT_EXCEEDED"
