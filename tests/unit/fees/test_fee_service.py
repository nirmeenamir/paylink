"""FeeService: the one door other modules use to ask about fees, commission and limits."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from src.fees.domain.admin import FeeAdminService
from src.fees.domain.config import FeeRuleConfig, LimitConfig
from src.fees.domain.service import FeeService
from src.fraud.domain.daily_limit import DailyLimitRule
from src.fraud.domain.models import FraudRequest
from src.shared.errors import NotFoundError
from src.shared.money import Money
from tests.fakes.audit import RecordingAuditLog
from tests.fakes.clock import FakeClock
from tests.fakes.fees_repos import InMemoryFeeRuleRepository, InMemoryLimitConfigRepository
from tests.fakes.fraud_ports import FakePaymentHistory

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

ELECTRICITY = uuid4()
MOBILE = uuid4()
TODAY = date(2026, 12, 15)


@pytest.fixture
def rules() -> InMemoryFeeRuleRepository:
    return InMemoryFeeRuleRepository(
        [
            FeeRuleConfig(
                id=uuid4(), service_id=ELECTRICITY, fee_type="fixed", fixed_amount=Money("2.50")
            ),
            FeeRuleConfig(
                id=uuid4(),
                service_id=MOBILE,
                fee_type="percentage",
                percentage=Decimal("1.50"),
                min_fee=Money("1.00"),
            ),
        ]
    )


@pytest.fixture
def limits() -> InMemoryLimitConfigRepository:
    return InMemoryLimitConfigRepository(
        [
            LimitConfig(
                id=uuid4(),
                verification_level="basic",
                daily_limit=Money("5000.00"),
                min_payment=Money("5.00"),
                max_payment=Money("10000.00"),
            ),
            LimitConfig(
                id=uuid4(),
                verification_level="verified",
                daily_limit=Money("30000.00"),
                min_payment=Money("5.00"),
                max_payment=Money("10000.00"),
            ),
        ]
    )


@pytest.fixture
def service(rules, limits) -> FeeService:
    return FeeService(rules=rules, limits=limits, commission_rate=Decimal("0.40"))


# ------------------------------------------------------------------- the fee
async def test_fee_comes_from_the_stored_rule(service):
    assert await service.calculate_fee(ELECTRICITY, Money("350"), TODAY) == Money("2.50")


async def test_each_service_has_its_own_rule(service):
    assert await service.calculate_fee(MOBILE, Money("100"), TODAY) == Money("1.50")
    assert await service.calculate_fee(MOBILE, Money("50"), TODAY) == Money("1.00")


async def test_fee_is_zero_during_a_promotion(service, rules):
    admin = FeeAdminService(
        rules=rules, limits=InMemoryLimitConfigRepository(), audit=RecordingAuditLog()
    )
    await admin.set_promotion(
        actor_id=uuid4(), service_id=ELECTRICITY, start=date(2026, 12, 1), end=date(2026, 12, 31)
    )
    assert await service.calculate_fee(ELECTRICITY, Money("350"), TODAY) == Money("0.00")
    assert await service.calculate_fee(ELECTRICITY, Money("350"), date(2027, 1, 1)) == Money("2.50")


async def test_unknown_service_is_not_found(service):
    with pytest.raises(NotFoundError):
        await service.calculate_fee(uuid4(), Money("350"), TODAY)


@pytest.mark.parametrize("amount", ["0", "-5"])
async def test_amount_must_be_positive(service, amount):
    with pytest.raises(ValueError):
        await service.calculate_fee(ELECTRICITY, Money(amount), TODAY)


async def test_an_admin_change_is_used_by_the_next_call(service, rules):
    admin = FeeAdminService(
        rules=rules, limits=InMemoryLimitConfigRepository(), audit=RecordingAuditLog()
    )
    await admin.update_fee_rule(
        actor_id=uuid4(), service_id=ELECTRICITY, fee_type="fixed", fixed_amount=Money("3.00")
    )
    assert await service.calculate_fee(ELECTRICITY, Money("350"), TODAY) == Money("3.00")


# ------------------------------------------------------------ the bill quote
async def test_quote_shows_amount_fee_and_total(service):
    quote = await service.quote(ELECTRICITY, Money("350.00"), TODAY)
    assert quote.amount == Money("350.00")
    assert quote.fee == Money("2.50")
    assert quote.total == Money("352.50")


# ------------------------------------------------------------- the commission
async def test_commission_is_40_percent_of_the_fee(service):
    assert service.calculate_commission(Money("2.50")) == Money("1.00")


async def test_no_fee_means_no_commission(service):
    assert service.calculate_commission(Money("0.00")) == Money("0.00")


@pytest.mark.parametrize("rate", ["-0.1", "1.1"])
async def test_commission_rate_must_be_between_0_and_1(rules, limits, rate):
    with pytest.raises(ValueError):
        FeeService(rules=rules, limits=limits, commission_rate=Decimal(rate))


# ------------------------------------------------------------------- limits
async def test_limits_for_a_level(service):
    limits = await service.limits_for("basic")
    assert limits.daily_limit == Money("5000.00")
    assert limits.min_payment == Money("5.00")
    assert limits.max_payment == Money("10000.00")


async def test_unknown_level_is_not_found(service):
    with pytest.raises(NotFoundError):
        await service.limits_for("gold")


async def test_daily_limit_for_a_level(service):
    assert await service.daily_limit_for("verified") == Money("30000.00")


# --------------------------------------------- Fraud reads limits through Fees
async def test_fraud_daily_limit_rule_uses_the_fee_service(service):
    clock = FakeClock()
    history = FakePaymentHistory(clock)
    history.record("sara", Money("4900"))
    rule = DailyLimitRule(history=history, limits=service, clock=clock)
    over = FraudRequest(user_id="sara", amount=Money("200"), verification_level="basic")
    within = FraudRequest(user_id="sara", amount=Money("100"), verification_level="basic")
    assert (await rule.handle(over)).passed is False
    assert (await rule.handle(within)).passed is True


async def test_fraud_follows_a_limit_changed_by_the_admin(service, limits):
    clock = FakeClock()
    history = FakePaymentHistory(clock)
    history.record("sara", Money("4900"))
    rule = DailyLimitRule(history=history, limits=service, clock=clock)
    request = FraudRequest(user_id="sara", amount=Money("200"), verification_level="basic")
    assert (await rule.handle(request)).passed is False

    admin = FeeAdminService(
        rules=InMemoryFeeRuleRepository(), limits=limits, audit=RecordingAuditLog()
    )
    await admin.update_limits(
        actor_id=uuid4(),
        verification_level="basic",
        daily_limit=Money("6000.00"),
        min_payment=Money("5.00"),
        max_payment=Money("10000.00"),
    )
    assert (await rule.handle(request)).passed is True
