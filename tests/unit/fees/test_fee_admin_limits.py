"""Admin edits the limits (FR-24) and every change is audited (FR-25)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from src.fees.domain.admin import FeeAdminService
from src.fees.domain.config import LimitConfig
from src.shared.errors import NotFoundError
from src.shared.money import Money
from tests.fakes.audit import RecordingAuditLog
from tests.fakes.fees_repos import InMemoryFeeRuleRepository, InMemoryLimitConfigRepository

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

ADMIN = uuid4()


class FailingAuditLog:
    async def record(self, **kwargs):
        raise RuntimeError("audit is down")


def limit(level: str, daily: str) -> LimitConfig:
    return LimitConfig(
        id=uuid4(),
        verification_level=level,
        daily_limit=Money(daily),
        min_payment=Money("5.00"),
        max_payment=Money("10000.00"),
    )


@pytest.fixture
def basic() -> LimitConfig:
    return limit("basic", "5000.00")


@pytest.fixture
def verified() -> LimitConfig:
    return limit("verified", "30000.00")


@pytest.fixture
def limits(basic, verified) -> InMemoryLimitConfigRepository:
    return InMemoryLimitConfigRepository([basic, verified])


@pytest.fixture
def audit() -> RecordingAuditLog:
    return RecordingAuditLog()


@pytest.fixture
def service(limits, audit) -> FeeAdminService:
    return FeeAdminService(rules=InMemoryFeeRuleRepository(), limits=limits, audit=audit)


async def update(service, **overrides):
    values = {
        "actor_id": ADMIN,
        "verification_level": "basic",
        "daily_limit": Money("6000.00"),
        "min_payment": Money("5.00"),
        "max_payment": Money("10000.00"),
    }
    values.update(overrides)
    return await service.update_limits(**values)


async def test_admin_can_raise_the_daily_limit(service, limits):
    await update(service)
    assert (await limits.get("basic")).daily_limit == Money("6000.00")


async def test_the_other_level_is_not_changed(service, limits):
    await update(service)
    assert (await limits.get("verified")).daily_limit == Money("30000.00")


async def test_the_change_is_audited(service, audit, basic):
    await update(service)
    assert len(audit.entries) == 1
    entry = audit.entries[0]
    assert entry.action == "limit_config.updated"
    assert entry.entity_type == "limit_config"
    assert entry.entity_id == basic.id
    assert entry.actor_id == ADMIN


async def test_audit_reason_shows_the_old_and_the_new_value(service, audit):
    await update(service)
    assert "5000.00" in audit.entries[0].reason
    assert "6000.00" in audit.entries[0].reason


async def test_admin_can_change_the_single_payment_range(service, limits):
    await update(service, min_payment=Money("10.00"), max_payment=Money("8000.00"))
    stored = await limits.get("basic")
    assert stored.min_payment == Money("10.00")
    assert stored.max_payment == Money("8000.00")


async def test_unknown_level_is_not_found_and_not_audited(service, audit):
    with pytest.raises(NotFoundError):
        await update(service, verification_level="gold")
    assert audit.entries == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"daily_limit": Money("-1.00")},
        {"daily_limit": Money("0.00")},
        {"min_payment": Money("0.00")},
        {"min_payment": Money("500.00"), "max_payment": Money("100.00")},
        {"daily_limit": Money("40000.00")},  # basic above verified (30,000)
    ],
    ids=["negative-daily", "zero-daily", "zero-min", "min-above-max", "basic-above-verified"],
)
async def test_invalid_values_change_nothing_and_are_not_audited(
    service, limits, audit, overrides
):
    with pytest.raises(ValueError):
        await update(service, **overrides)
    assert (await limits.get("basic")).daily_limit == Money("5000.00")
    assert audit.entries == []


async def test_if_the_audit_fails_the_change_is_not_saved(limits):
    service = FeeAdminService(
        rules=InMemoryFeeRuleRepository(), limits=limits, audit=FailingAuditLog()
    )
    with pytest.raises(RuntimeError):
        await update(service)
    assert (await limits.get("basic")).daily_limit == Money("5000.00")
