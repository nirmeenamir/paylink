"""Admin edits fee rules and promotions (FR-24) and every change is audited (FR-25)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from src.fees.domain.admin import FeeAdminService
from src.fees.domain.config import FeeRuleConfig
from src.shared.errors import NotFoundError
from src.shared.money import Money
from tests.fakes.audit import RecordingAuditLog
from tests.fakes.fees_repos import InMemoryFeeRuleRepository, InMemoryLimitConfigRepository

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

ADMIN = uuid4()
SERVICE = uuid4()
TODAY = date(2026, 12, 14)


class FailingAuditLog:
    async def record(self, **kwargs):
        raise RuntimeError("audit is down")


@pytest.fixture
def electricity() -> FeeRuleConfig:
    return FeeRuleConfig(
        id=uuid4(), service_id=SERVICE, fee_type="fixed", fixed_amount=Money("2.50")
    )


@pytest.fixture
def rules(electricity) -> InMemoryFeeRuleRepository:
    return InMemoryFeeRuleRepository([electricity])


@pytest.fixture
def audit() -> RecordingAuditLog:
    return RecordingAuditLog()


@pytest.fixture
def service(rules, audit) -> FeeAdminService:
    return FeeAdminService(rules=rules, limits=InMemoryLimitConfigRepository(), audit=audit)


# ------------------------------------------------------------- change the fee
async def test_admin_can_change_the_fixed_fee(service, rules):
    await service.update_fee_rule(
        actor_id=ADMIN, service_id=SERVICE, fee_type="fixed", fixed_amount=Money("3.00")
    )
    stored = await rules.get_by_service(SERVICE)
    assert stored.to_rule().calculate(Money("350"), on=TODAY) == Money("3.00")


async def test_the_fee_change_is_audited(service, audit, electricity):
    await service.update_fee_rule(
        actor_id=ADMIN, service_id=SERVICE, fee_type="fixed", fixed_amount=Money("3.00")
    )
    assert len(audit.entries) == 1
    entry = audit.entries[0]
    assert entry.action == "fee_rule.updated"
    assert entry.entity_type == "fee_rule"
    assert entry.entity_id == electricity.id
    assert entry.actor_id == ADMIN
    assert "2.50" in entry.reason
    assert "3.00" in entry.reason


async def test_admin_can_change_the_fee_type(service, rules, electricity):
    await service.update_fee_rule(
        actor_id=ADMIN,
        service_id=SERVICE,
        fee_type="percentage",
        percentage=Decimal("1.50"),
        min_fee=Money("1.00"),
    )
    stored = await rules.get_by_service(SERVICE)
    assert stored.id == electricity.id
    assert stored.to_rule().calculate(Money("100"), on=TODAY) == Money("1.50")


async def test_changing_the_fee_keeps_the_promotion(service, rules):
    await service.set_promotion(
        actor_id=ADMIN, service_id=SERVICE, start=date(2026, 12, 1), end=date(2026, 12, 31)
    )
    await service.update_fee_rule(
        actor_id=ADMIN, service_id=SERVICE, fee_type="fixed", fixed_amount=Money("3.00")
    )
    stored = await rules.get_by_service(SERVICE)
    assert stored.promo_start == date(2026, 12, 1)
    assert stored.promo_end == date(2026, 12, 31)


async def test_unknown_service_is_not_found_and_not_audited(service, audit):
    with pytest.raises(NotFoundError):
        await service.update_fee_rule(
            actor_id=ADMIN, service_id=uuid4(), fee_type="fixed", fixed_amount=Money("3.00")
        )
    assert audit.entries == []


async def test_invalid_fee_changes_nothing_and_is_not_audited(service, rules, audit):
    with pytest.raises(ValueError):
        await service.update_fee_rule(
            actor_id=ADMIN,
            service_id=SERVICE,
            fee_type="percentage",
            percentage=Decimal("150"),
            min_fee=Money("1.00"),
        )
    stored = await rules.get_by_service(SERVICE)
    assert stored.fee_type == "fixed"
    assert stored.fixed_amount == Money("2.50")
    assert audit.entries == []


async def test_if_the_audit_fails_the_fee_change_is_not_saved(rules):
    service = FeeAdminService(
        rules=rules, limits=InMemoryLimitConfigRepository(), audit=FailingAuditLog()
    )
    with pytest.raises(RuntimeError):
        await service.update_fee_rule(
            actor_id=ADMIN, service_id=SERVICE, fee_type="fixed", fixed_amount=Money("3.00")
        )
    assert (await rules.get_by_service(SERVICE)).fixed_amount == Money("2.50")


# ---------------------------------------------------------------- promotions
async def test_admin_can_set_a_promotion(service, rules):
    await service.set_promotion(
        actor_id=ADMIN, service_id=SERVICE, start=date(2026, 12, 1), end=date(2026, 12, 31)
    )
    stored = await rules.get_by_service(SERVICE)
    assert stored.to_rule().calculate(Money("350"), on=TODAY) == Money("0.00")


async def test_setting_a_promotion_is_audited(service, audit, electricity):
    await service.set_promotion(
        actor_id=ADMIN, service_id=SERVICE, start=date(2026, 12, 1), end=date(2026, 12, 31)
    )
    entry = audit.entries[0]
    assert entry.action == "fee_rule.promotion_set"
    assert entry.entity_type == "fee_rule"
    assert entry.entity_id == electricity.id
    assert entry.actor_id == ADMIN
    assert "2026-12-01" in entry.reason
    assert "2026-12-31" in entry.reason


async def test_promotion_end_before_start_is_rejected(service, rules, audit):
    with pytest.raises(ValueError):
        await service.set_promotion(
            actor_id=ADMIN, service_id=SERVICE, start=date(2026, 12, 31), end=date(2026, 12, 1)
        )
    stored = await rules.get_by_service(SERVICE)
    assert stored.promo_start is None
    assert audit.entries == []


async def test_promotion_for_an_unknown_service_is_not_found(service):
    with pytest.raises(NotFoundError):
        await service.set_promotion(
            actor_id=ADMIN, service_id=uuid4(), start=TODAY, end=TODAY
        )


async def test_admin_can_clear_a_promotion(service, rules, audit):
    await service.set_promotion(
        actor_id=ADMIN, service_id=SERVICE, start=date(2026, 12, 1), end=date(2026, 12, 31)
    )
    await service.clear_promotion(actor_id=ADMIN, service_id=SERVICE)
    stored = await rules.get_by_service(SERVICE)
    assert stored.promo_start is None
    assert stored.promo_end is None
    assert stored.to_rule().calculate(Money("350"), on=TODAY) == Money("2.50")
    assert audit.entries[-1].action == "fee_rule.promotion_cleared"
