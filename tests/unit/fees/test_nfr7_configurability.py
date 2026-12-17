"""NFR-7 Configurability: Fees rules come from configuration, not code.

Changing a configuration value changes the next result without a code change
(docs/requirements.md NFR-7).
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest
import pytest_asyncio

from src.core.config import get_business_config
from src.fees import FeeAdminService, build_fee_service
from src.fees.models import FeeRuleModel, FeeType, LimitConfigModel
from src.fees.repository import SqlFeeRuleRepository, SqlLimitConfigRepository
from src.shared.money import Money
from tests.fakes.audit import RecordingAuditLog

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

TODAY = date(2026, 12, 16)


@pytest.fixture
def config_override(monkeypatch):
    """Set PAYLINK_* env overrides and refresh the cached BusinessConfig."""

    def _set(**env: str) -> None:
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        get_business_config.cache_clear()

    yield _set
    get_business_config.cache_clear()


@pytest_asyncio.fixture
async def seeded(db_session):
    service_id = uuid.uuid4()
    db_session.add_all(
        [
            FeeRuleModel(
                id=uuid.uuid4(),
                service_id=service_id,
                fee_type=FeeType.FIXED,
                fixed_amount=Money("2.50"),
            ),
            LimitConfigModel(
                id=uuid.uuid4(),
                verification_level="basic",
                daily_limit=Money("5000.00"),
                min_payment=Money("5.00"),
                max_payment=Money("10000.00"),
            ),
        ]
    )
    await db_session.flush()
    return service_id


async def test_changing_the_commission_rate_config_changes_the_commission(
    db_session, config_override
):
    config_override(PAYLINK_COMMISSION__RATE="0.50")

    service = build_fee_service(db_session)

    assert service.calculate_commission(Money("2.50")) == Money("1.25")


async def test_changing_the_promotion_fee_config_changes_the_fee_in_a_promotion(
    db_session, seeded, config_override
):
    admin = FeeAdminService(
        rules=SqlFeeRuleRepository(db_session),
        limits=SqlLimitConfigRepository(db_session),
        audit=RecordingAuditLog(),
    )
    await admin.set_promotion(
        actor_id=uuid.uuid4(),
        service_id=seeded,
        start=date(2026, 12, 1),
        end=date(2026, 12, 31),
    )
    config_override(PAYLINK_FEES__PROMOTION_FEE="1.50")

    service = build_fee_service(db_session)
    fee = await service.calculate_fee(seeded, Money("350.00"), TODAY)

    assert fee == Money("1.50")
