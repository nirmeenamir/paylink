from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from src.biller_catalog.models import BillerModel, BillerServiceModel
from src.core.database import Base
from src.core.model_registry import load_models
from src.identity.models import User
from src.payment.models import Payment, PaymentStatus
from src.shared.money import Money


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
        total_amount: str | Money | None = None,
        state: PaymentStatus = PaymentStatus.COMPLETED,
        created_at: datetime | None = None,
    ) -> Payment:
        nonlocal counter
        counter += 1
        bill_amount = Money(amount)
        payment = Payment(
            reference=f"PL-TEST-{counter:04d}",
            idempotency_key=f"idem-{counter:04d}",
            customer_id=customer.id,
            service_id=service.id,
            bill_reference=f"BILL-{counter:04d}",
            amount=bill_amount,
            total_amount=(
                Money(total_amount) if total_amount is not None else bill_amount
            ),
            state=state,
            created_at=created_at or datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
        )
        db_session.add(payment)
        await db_session.flush()
        return payment

    return _add
