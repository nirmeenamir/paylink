"""NFR-7 Configurability: Fraud and Biller Integration settings come from configuration.

Changing a configuration value changes the next result without a code change
(docs/requirements.md NFR-7).
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
import pytest_asyncio

from src.biller_catalog.models import BillerModel, BillerServiceModel
from src.core.config import get_business_config
from src.fees.models import LimitConfigModel
from src.fraud import FraudRequest, build_fraud_chain
from src.identity.models import User
from src.payment.models import Payment, PaymentStatus
from src.shared.money import Money
from tests.fakes.clock import FakeClock

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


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
async def limit_config(db_session):
    db_session.add(
        LimitConfigModel(
            id=uuid.uuid4(),
            verification_level="basic",
            daily_limit=Money("5000.00"),
            min_payment=Money("5.00"),
            max_payment=Money("10000.00"),
        )
    )
    await db_session.flush()


async def test_changing_the_velocity_config_changes_the_fraud_chain(
    db_session, limit_config, config_override
):
    biller = BillerModel(code="B-VEL", name="Biller", protocol="REST")
    db_session.add(biller)
    await db_session.flush()
    biller_service = BillerServiceModel(
        biller_id=biller.id,
        name="Electricity",
        min_amount=Money("1.00"),
        max_amount=Money("10000.00"),
    )
    db_session.add(biller_service)
    await db_session.flush()
    customer = User(
        full_name="Sara", phone="01010000099", email="sara99@example.org", password_hash="x"
    )
    db_session.add(customer)
    await db_session.flush()
    clock = FakeClock()
    for _ in range(2):
        db_session.add(
            Payment(
                reference=f"PL-{uuid.uuid4().hex[:8]}",
                idempotency_key=f"idem-{uuid.uuid4().hex[:8]}",
                customer_id=customer.id,
                service_id=biller_service.id,
                bill_reference="METER-1",
                amount=Money("10.00"),
                total_amount=Money("10.00"),
                state=PaymentStatus.COMPLETED,
                created_at=clock.now() - timedelta(seconds=10),
            )
        )
    await db_session.flush()

    config_override(PAYLINK_FRAUD__VELOCITY_MAX_PAYMENTS="2")

    chain = build_fraud_chain(db_session, clock=clock)
    result = await chain.check(
        FraudRequest(
            user_id=str(customer.id), amount=Money("10.00"), verification_level="basic"
        )
    )

    assert result.passed is False
    assert result.code == "VELOCITY_EXCEEDED"
