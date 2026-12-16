"""SQL repositories: the real storage behind the fee and limit ports."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from src.fees.domain.admin import FeeAdminService
from src.fees.domain.config import FeeRuleConfig, LimitConfig
from src.fees.domain.service import FeeService
from src.fees.models import FeeRuleModel, LimitConfigModel
from src.fees.repository import SqlFeeRuleRepository, SqlLimitConfigRepository
from src.shared.money import Money
from tests.fakes.audit import RecordingAuditLog

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

TODAY = date(2026, 12, 15)


def fixed(service_id=None, amount: str = "2.50", **overrides) -> FeeRuleConfig:
    return FeeRuleConfig(
        id=uuid4(),
        service_id=service_id or uuid4(),
        fee_type="fixed",
        fixed_amount=Money(amount),
        **overrides,
    )


def basic_limits(daily: str = "5000.00") -> LimitConfig:
    return LimitConfig(
        id=uuid4(),
        verification_level="basic",
        daily_limit=Money(daily),
        min_payment=Money("5.00"),
        max_payment=Money("10000.00"),
    )


# ------------------------------------------------------------------ fee rules
async def test_a_fixed_rule_is_saved_and_read_back(db_session):
    repo = SqlFeeRuleRepository(db_session)
    config = fixed()
    await repo.save(config)
    assert await repo.get_by_service(config.service_id) == config


async def test_a_percentage_rule_keeps_the_percent_exactly(db_session):
    repo = SqlFeeRuleRepository(db_session)
    config = FeeRuleConfig(
        id=uuid4(),
        service_id=uuid4(),
        fee_type="percentage",
        percentage=Decimal("1.50"),
        min_fee=Money("1.00"),
    )
    await repo.save(config)
    stored = await repo.get_by_service(config.service_id)
    assert stored == config
    assert stored.percentage == Decimal("1.50")


async def test_a_tiered_rule_is_saved_and_read_back(db_session):
    repo = SqlFeeRuleRepository(db_session)
    config = FeeRuleConfig(
        id=uuid4(),
        service_id=uuid4(),
        fee_type="tiered",
        tier_threshold=Money("200.00"),
        tier_low_fee=Money("2.00"),
        tier_high_fee=Money("4.00"),
    )
    await repo.save(config)
    assert await repo.get_by_service(config.service_id) == config


async def test_promotion_dates_are_kept(db_session):
    repo = SqlFeeRuleRepository(db_session)
    config = fixed(promo_start=date(2026, 12, 1), promo_end=date(2026, 12, 31))
    await repo.save(config)
    stored = await repo.get_by_service(config.service_id)
    assert (stored.promo_start, stored.promo_end) == (date(2026, 12, 1), date(2026, 12, 31))


async def test_unknown_service_gives_none(db_session):
    assert await SqlFeeRuleRepository(db_session).get_by_service(uuid4()) is None


async def test_saving_again_updates_the_same_row(db_session):
    repo = SqlFeeRuleRepository(db_session)
    config = fixed()
    await repo.save(config)
    await repo.save(
        FeeRuleConfig(
            id=config.id,
            service_id=config.service_id,
            fee_type="fixed",
            fixed_amount=Money("3.00"),
        )
    )
    stored = await repo.get_by_service(config.service_id)
    assert stored.fixed_amount == Money("3.00")
    rows = await db_session.scalar(select(func.count()).select_from(FeeRuleModel))
    assert rows == 1


async def test_each_service_keeps_its_own_rule(db_session):
    repo = SqlFeeRuleRepository(db_session)
    first, second = fixed(amount="2.50"), fixed(amount="3.00")
    await repo.save(first)
    await repo.save(second)
    assert (await repo.get_by_service(first.service_id)).fixed_amount == Money("2.50")
    assert (await repo.get_by_service(second.service_id)).fixed_amount == Money("3.00")


# --------------------------------------------------------------------- limits
async def test_limits_are_saved_and_read_back(db_session):
    repo = SqlLimitConfigRepository(db_session)
    config = basic_limits()
    await repo.save(config)
    assert await repo.get("basic") == config


async def test_unknown_level_gives_none(db_session):
    assert await SqlLimitConfigRepository(db_session).get("gold") is None


async def test_saving_limits_again_updates_the_same_row(db_session):
    repo = SqlLimitConfigRepository(db_session)
    config = basic_limits()
    await repo.save(config)
    await repo.save(
        LimitConfig(
            id=config.id,
            verification_level="basic",
            daily_limit=Money("6000.00"),
            min_payment=config.min_payment,
            max_payment=config.max_payment,
        )
    )
    assert (await repo.get("basic")).daily_limit == Money("6000.00")
    rows = await db_session.scalar(select(func.count()).select_from(LimitConfigModel))
    assert rows == 1


# ------------------------------------------- the services work on the database
async def test_admin_and_fee_service_work_together_on_the_database(db_session):
    rules = SqlFeeRuleRepository(db_session)
    limits = SqlLimitConfigRepository(db_session)
    config = fixed()
    await rules.save(config)
    await limits.save(basic_limits())
    admin = FeeAdminService(rules=rules, limits=limits, audit=RecordingAuditLog())
    service = FeeService(rules=rules, limits=limits, commission_rate=Decimal("0.40"))

    assert await service.calculate_fee(config.service_id, Money("350"), TODAY) == Money("2.50")
    await admin.update_fee_rule(
        actor_id=uuid4(),
        service_id=config.service_id,
        fee_type="fixed",
        fixed_amount=Money("3.00"),
    )
    assert await service.calculate_fee(config.service_id, Money("350"), TODAY) == Money("3.00")

    await admin.update_limits(
        actor_id=uuid4(),
        verification_level="basic",
        daily_limit=Money("6000.00"),
        min_payment=Money("5.00"),
        max_payment=Money("10000.00"),
    )
    assert await service.daily_limit_for("basic") == Money("6000.00")
