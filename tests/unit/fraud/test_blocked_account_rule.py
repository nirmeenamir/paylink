"""BlockedAccountRule: a blocked account cannot pay (support block or velocity block)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from src.fraud.domain.blocked_account import BlockedAccountRule
from src.fraud.domain.models import FraudRequest

from src.shared.money import Money
from tests.fakes.clock import FakeClock
from tests.fakes.fraud_ports import FakeAccountDirectory

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def accounts() -> FakeAccountDirectory:
    return FakeAccountDirectory()


@pytest.fixture
def rule(accounts, clock) -> BlockedAccountRule:
    return BlockedAccountRule(accounts=accounts, clock=clock)


def request(user: str = "sara") -> FraudRequest:
    return FraudRequest(user_id=user, amount=Money("10"), verification_level="basic")


async def test_normal_account_passes(rule):
    assert (await rule.handle(request())).passed is True


async def test_account_blocked_by_support_is_rejected(rule, accounts):
    accounts.block_permanently("sara")
    result = await rule.handle(request())
    assert result.passed is False
    assert result.code == "ACCOUNT_BLOCKED"
    assert "blocked" in result.reason.lower()


async def test_account_in_a_temporary_block_is_rejected(rule, accounts, clock):
    await accounts.block_temporarily("sara", clock.now() + timedelta(minutes=10), "velocity")
    assert (await rule.handle(request())).passed is False


async def test_temporary_block_ends_after_ten_minutes(rule, accounts, clock):
    await accounts.block_temporarily("sara", clock.now() + timedelta(minutes=10), "velocity")
    clock.advance(minutes=10)
    assert (await rule.handle(request())).passed is True


async def test_blocking_one_customer_does_not_block_another(rule, accounts):
    accounts.block_permanently("omar")
    assert (await rule.handle(request("sara"))).passed is True
