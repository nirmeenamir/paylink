from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from src.biller_catalog.models import BillerModel, BillerServiceModel
from src.core.database import Base
from src.core.model_registry import load_models
from src.fees.models import FeeRuleModel, FeeType, LimitConfigModel
from src.identity.models import User, UserRole, VerificationLevel
from src.payment.models import Payment, PaymentStatus
from src.shared.money import Money
from src.wallet.service import create_for_user, top_up
from tests.fakes.audit import RecordingAuditLog
from tests.fakes.clock import FakeClock
from tests.fakes.events import RecordingEventPublisher
from tests.fakes.payment import FakeBillerAdapter, FakeBillerProvider


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
    )
    load_models()
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncSession(bind=engine, expire_on_commit=False) as session:
            yield session
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def add_user(
    db_session: AsyncSession,
) -> Callable[[], Awaitable[User]]:
    counter = 0

    async def _add() -> User:
        nonlocal counter
        counter += 1
        user = User(
            full_name=f"Payment User {counter}",
            phone=f"0110000{counter:04d}",
            email=f"payment-user-{counter}@example.org",
            password_hash="not-used",
        )
        db_session.add(user)
        await db_session.flush()
        return user

    return _add


@pytest_asyncio.fixture
async def service(db_session: AsyncSession) -> BillerServiceModel:
    biller = BillerModel(
        code=f"BILLER-{uuid.uuid4().hex[:8]}",
        name="Test Biller",
        protocol="REST",
    )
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
    return biller_service


@pytest_asyncio.fixture
async def add_payment(
    db_session: AsyncSession, service: BillerServiceModel
) -> Callable[..., Awaitable[Payment]]:
    counter = 0

    async def _add(
        customer: User,
        *,
        amount: str | Money = "100.00",
        fee_amount: str | Money = "0.00",
        total_amount: str | Money | None = None,
        state: PaymentStatus = PaymentStatus.COMPLETED,
        created_at: datetime | None = None,
        agent: User | None = None,
        biller_service: BillerServiceModel | None = None,
        reference: str | None = None,
        idempotency_key: str | None = None,
        bill_reference: str | None = None,
        failure_reason: str | None = None,
        biller_transaction_id: str | None = None,
    ) -> Payment:
        nonlocal counter
        counter += 1
        bill_amount = Money(amount)
        fee = Money(fee_amount)
        payment = Payment(
            reference=reference or f"PL-TEST-{counter:04d}",
            idempotency_key=idempotency_key or f"idem-{counter:04d}",
            customer_id=customer.id,
            agent_id=agent.id if agent is not None else None,
            service_id=(
                biller_service.id if biller_service is not None else service.id
            ),
            bill_reference=bill_reference or f"BILL-{counter:04d}",
            amount=bill_amount,
            fee_amount=fee,
            total_amount=(
                Money(total_amount) if total_amount is not None else bill_amount + fee
            ),
            state=state,
            failure_reason=failure_reason,
            biller_transaction_id=biller_transaction_id,
            created_at=created_at or datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
        )
        db_session.add(payment)
        await db_session.flush()
        return payment

    return _add


@pytest_asyncio.fixture
async def add_agent(
    db_session: AsyncSession,
) -> Callable[[], Awaitable[User]]:
    counter = 0

    async def _add() -> User:
        nonlocal counter
        counter += 1
        agent = User(
            full_name=f"Payment Agent {counter}",
            phone=f"0120000{counter:04d}",
            email=f"payment-agent-{counter}@example.org",
            password_hash="not-used",
            role=UserRole.AGENT,
        )
        db_session.add(agent)
        await db_session.flush()
        return agent

    return _add


@pytest_asyncio.fixture
async def funded_customer(
    db_session: AsyncSession,
    add_user: Callable[[], Awaitable[User]],
) -> Callable[..., Awaitable[User]]:
    async def _add(
        balance: str | Money = "1000.00",
        *,
        verified: bool = False,
    ) -> User:
        customer = await add_user()
        customer.verification_level = (
            VerificationLevel.VERIFIED if verified else VerificationLevel.BASIC
        )
        await create_for_user(db_session, customer.id)
        await top_up(db_session, customer.id, Money(balance), description="test funding")
        await db_session.flush()
        return customer

    return _add


@pytest_asyncio.fixture
async def electricity_service(db_session: AsyncSession) -> BillerServiceModel:
    biller = BillerModel(code="ELECTROCO", name="ElectricCo", protocol="REST")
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
    db_session.add(
        FeeRuleModel(
            service_id=service.id,
            fee_type=FeeType.FIXED,
            fixed_amount=Money("2.50"),
        )
    )
    for level, daily_limit in (("basic", "5000.00"), ("verified", "30000.00")):
        db_session.add(
            LimitConfigModel(
                verification_level=level,
                daily_limit=Money(daily_limit),
                min_payment=Money("5.00"),
                max_payment=Money("10000.00"),
            )
        )
    await db_session.flush()
    return service


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def audit_log() -> RecordingAuditLog:
    return RecordingAuditLog()


@pytest.fixture
def publisher() -> RecordingEventPublisher:
    return RecordingEventPublisher()


@pytest.fixture
def biller_adapter() -> FakeBillerAdapter:
    return FakeBillerAdapter()


@pytest.fixture
def biller_provider(biller_adapter: FakeBillerAdapter) -> FakeBillerProvider:
    return FakeBillerProvider({"ELECTROCO": biller_adapter})
