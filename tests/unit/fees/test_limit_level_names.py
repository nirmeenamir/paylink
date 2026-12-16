"""Identity stores the level as BASIC / VERIFIED; Fees keeps basic / verified.

Whatever case the caller uses, the same limits must be found.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from src.fees.domain.admin import FeeAdminService
from src.fees.domain.config import LimitConfig
from src.fees.domain.service import FeeService
from src.shared.errors import NotFoundError
from src.shared.money import Money
from tests.fakes.audit import RecordingAuditLog
from tests.fakes.fees_repos import InMemoryFeeRuleRepository, InMemoryLimitConfigRepository

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


def limit(level: str, daily: str) -> LimitConfig:
    return LimitConfig(
        id=uuid4(),
        verification_level=level,
        daily_limit=Money(daily),
        min_payment=Money("5.00"),
        max_payment=Money("10000.00"),
    )


@pytest.fixture
def limits() -> InMemoryLimitConfigRepository:
    return InMemoryLimitConfigRepository([limit("basic", "5000.00"), limit("verified", "30000.00")])


@pytest.fixture
def service(limits) -> FeeService:
    return FeeService(
        rules=InMemoryFeeRuleRepository(), limits=limits, commission_rate=Decimal("0.40")
    )


@pytest.mark.parametrize("level", ["basic", "BASIC", "Basic"])
async def test_limits_are_found_in_any_case(service, level):
    assert (await service.limits_for(level)).daily_limit == Money("5000.00")


async def test_daily_limit_for_the_identity_level_name(service):
    assert await service.daily_limit_for("VERIFIED") == Money("30000.00")


async def test_unknown_level_is_still_not_found(service):
    with pytest.raises(NotFoundError):
        await service.limits_for("GOLD")


async def test_admin_can_use_the_identity_level_name(limits):
    audit = RecordingAuditLog()
    admin = FeeAdminService(rules=InMemoryFeeRuleRepository(), limits=limits, audit=audit)
    await admin.update_limits(
        actor_id=uuid4(),
        verification_level="BASIC",
        daily_limit=Money("6000.00"),
        min_payment=Money("5.00"),
        max_payment=Money("10000.00"),
    )
    assert (await limits.get("basic")).daily_limit == Money("6000.00")
    assert len(audit.entries) == 1
