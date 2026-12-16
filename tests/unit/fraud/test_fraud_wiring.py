"""build_fraud_chain: the Fraud chain wired to the real modules.

Fraud owns no tables (ADR-003). The chain reads limits from Fees, payment history
from Payment Processing and blocked status from Identity through their public
interfaces.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from src.biller_catalog.models import BillerModel, BillerServiceModel
from src.fees.models import LimitConfigModel
from src.fraud import FraudChain, FraudRequest, build_fraud_chain
from src.fraud.adapters.payment import SqlPaymentHistory
from src.identity.models import User
from src.payment.models import Payment, PaymentStatus
from src.shared.money import Money
from tests.fakes.clock import FakeClock

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


async def add_service(db_session) -> BillerServiceModel:
    biller = BillerModel(
        code=f"B-{uuid.uuid4().hex[:6]}", name="Biller", protocol="REST"
    )
    db_session.add(biller)
    await db_session.flush()
    service = BillerServiceModel(
        biller_id=biller.id,
        name="Electricity",
        min_amount=Money("1.00"),
        max_amount=Money("10000.00"),
    )
    db_session.add(service)
    await db_session.flush()
    return service


async def add_payment(
    db_session,
    user: User,
    service: BillerServiceModel,
    amount: str,
    created_at: datetime,
    state: PaymentStatus = PaymentStatus.COMPLETED,
) -> Payment:
    payment = Payment(
        reference=f"PL-{uuid.uuid4().hex[:8]}",
        idempotency_key=f"idem-{uuid.uuid4().hex[:8]}",
        customer_id=user.id,
        service_id=service.id,
        bill_reference="METER-1",
        amount=Money(amount),
        total_amount=Money(amount),
        state=state,
        created_at=created_at,
    )
    db_session.add(payment)
    await db_session.flush()
    return payment


@pytest.fixture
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


def request(user: User, amount: str = "10.00") -> FraudRequest:
    return FraudRequest(
        user_id=str(user.id), amount=Money(amount), verification_level="basic"
    )


# ------------------------------------------------------- SqlPaymentHistory
async def test_sql_payment_history_reads_the_payments_through_the_payment_service(
    db_session,
):
    service = await add_service(db_session)
    customer = User(
        full_name="Sara", phone="01010000001", email="sara@example.org", password_hash="x"
    )
    db_session.add(customer)
    await db_session.flush()
    day = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    await add_payment(db_session, customer, service, "100.00", day)
    await add_payment(
        db_session, customer, service, "500.00", day, state=PaymentStatus.FAILED
    )

    history = SqlPaymentHistory(db_session)

    assert await history.total_paid_on(str(customer.id), day.date()) == Money("100.00")
    # Failed attempts count for velocity, initiated ones do not (Payment's query).
    assert await history.count_since(str(customer.id), day) == 2


# ---------------------------------------------------- build_fraud_chain
async def test_the_chain_rejects_a_payment_above_the_daily_limit(
    db_session, limit_config
):
    service = await add_service(db_session)
    customer = User(
        full_name="Sara", phone="01010000002", email="sara2@example.org", password_hash="x"
    )
    db_session.add(customer)
    await db_session.flush()
    clock = FakeClock()
    await add_payment(db_session, customer, service, "4900.00", clock.now())

    chain = build_fraud_chain(db_session, clock=clock)
    result = await chain.check(request(customer, "200.00"))

    assert isinstance(chain, FraudChain)
    assert result.passed is False
    assert result.code == "DAILY_LIMIT_EXCEEDED"


async def test_the_chain_rejects_a_blocked_account(db_session, limit_config):
    customer = User(
        full_name="Sara",
        phone="01010000003",
        email="sara3@example.org",
        password_hash="x",
        is_blocked=True,
    )
    db_session.add(customer)
    await db_session.flush()
    clock = FakeClock()

    chain = build_fraud_chain(db_session, clock=clock)
    result = await chain.check(request(customer))

    assert result.passed is False
    assert result.code == "ACCOUNT_BLOCKED"


async def test_the_chain_passes_a_fresh_account(db_session, limit_config):
    customer = User(
        full_name="Sara", phone="01010000004", email="sara4@example.org", password_hash="x"
    )
    db_session.add(customer)
    await db_session.flush()
    clock = FakeClock()

    chain = build_fraud_chain(db_session, clock=clock)
    result = await chain.check(request(customer))

    assert result.passed is True


async def test_the_velocity_rule_blocks_after_five_payments_in_a_minute(
    db_session, limit_config
):
    service = await add_service(db_session)
    customer = User(
        full_name="Sara", phone="01010000005", email="sara5@example.org", password_hash="x"
    )
    db_session.add(customer)
    await db_session.flush()
    clock = FakeClock()
    for index in range(5):
        await add_payment(
            db_session,
            customer,
            service,
            "10.00",
            clock.now() - timedelta(seconds=50 - index),
        )

    chain = build_fraud_chain(db_session, clock=clock)
    result = await chain.check(request(customer))

    assert result.passed is False
    assert result.code == "VELOCITY_EXCEEDED"
    stored = await db_session.get(User, customer.id)
    assert stored.is_blocked is True
    assert stored.blocked_until is not None
