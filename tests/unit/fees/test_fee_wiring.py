"""build_fee_service: the Fees public service wired to the database and configuration."""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest
import pytest_asyncio

from src.fees import CommissionService, FeeService, build_commission_service, build_fee_service
from src.fees.domain.admin import FeeAdminService
from src.fees.models import FeeRuleModel, FeeType, LimitConfigModel
from src.fees.repository import SqlFeeRuleRepository, SqlLimitConfigRepository
from src.shared.money import Money
from tests.fakes.audit import RecordingAuditLog

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

TODAY = date(2026, 12, 16)


@pytest_asyncio.fixture
async def seeded(db_session):
    service_id = uuid4()
    db_session.add_all(
        [
            FeeRuleModel(
                id=uuid4(),
                service_id=service_id,
                fee_type=FeeType.FIXED,
                fixed_amount=Money("2.50"),
            ),
            LimitConfigModel(
                id=uuid4(),
                verification_level="basic",
                daily_limit=Money("5000.00"),
                min_payment=Money("5.00"),
                max_payment=Money("10000.00"),
            ),
        ]
    )
    await db_session.flush()
    return service_id


async def test_build_fee_service_reads_the_stored_rule_and_limits(db_session, seeded):
    service = build_fee_service(db_session)

    assert isinstance(service, FeeService)
    quote = await service.quote(seeded, Money("350.00"), TODAY)
    assert (quote.fee, quote.total) == (Money("2.50"), Money("352.50"))
    assert await service.daily_limit_for("basic") == Money("5000.00")


async def test_the_commission_rate_comes_from_the_business_configuration(db_session):
    service = build_fee_service(db_session)

    assert service.calculate_commission(Money("2.50")) == Money("1.00")


async def test_an_admin_change_is_used_by_the_same_service(db_session, seeded):
    service = build_fee_service(db_session)
    admin = FeeAdminService(
        rules=SqlFeeRuleRepository(db_session),
        limits=SqlLimitConfigRepository(db_session),
        audit=RecordingAuditLog(),
    )

    await admin.update_limits(
        actor_id=uuid4(),
        verification_level="basic",
        daily_limit=Money("6000.00"),
        min_payment=Money("5.00"),
        max_payment=Money("10000.00"),
    )

    assert await service.daily_limit_for("basic") == Money("6000.00")


async def test_build_commission_service_reads_the_configured_rate(db_session):
    service = build_commission_service(db_session)

    assert isinstance(service, CommissionService)
    record = await service.record(
        payment_id=uuid4(), agent_id=uuid4(), fee=Money("2.50")
    )
    assert record.amount == Money("1.00")


async def test_build_commission_service_stores_a_row_for_the_payments(db_session):
    service = build_commission_service(db_session)
    payment_id = uuid4()

    await service.record(payment_id=payment_id, agent_id=uuid4(), fee=Money("2.50"))

    assert await service.total_for_payments([payment_id]) == Money("1.00")
    assert await service.total_for_payments([]) == Money("0.00")
