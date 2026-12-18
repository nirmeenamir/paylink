from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from src.biller_catalog.models import BillerModel, BillerServiceModel
from src.core.database import Base
from src.core.model_registry import load_models
from src.fees import build_fee_service
from src.fees.domain.admin import FeeAdminService
from src.fees.models import FeeRuleModel, FeeType, LimitConfigModel
from src.fees.repository import SqlFeeRuleRepository, SqlLimitConfigRepository
from src.identity.models import User, UserRole
from src.identity.security import create_token
from src.payment.ports.biller import BillerOutcome, BillerResult
from src.payment.schema import PaymentCreateRequest
from src.payment.services.initiation import create_payment
from src.shared.audit import AuditLogService
from src.shared.models import AuditLog
from src.shared.money import Money
from src.wallet.models import LedgerEntry
from src.wallet.service import create_for_user, top_up
from tests.fakes.events import RecordingEventPublisher
from tests.fakes.payment import (
    FakeBillerAdapter,
    FakeBillerProvider,
    ScriptedFraudChain,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


@pytest_asyncio.fixture
async def nfr_db_session() -> AsyncIterator[AsyncSession]:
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


def _user(role: UserRole, suffix: str) -> User:
    return User(
        full_name=f"NFR User {suffix}",
        phone=f"0100000{suffix}",
        email=f"nfr-{suffix}@example.org",
        password_hash="not-used",
        role=role,
    )


async def _seed_service(session: AsyncSession) -> BillerServiceModel:
    biller = BillerModel(code="ELECTROCO", name="ElectroCo", protocol="REST")
    session.add(biller)
    await session.flush()
    service = BillerServiceModel(
        biller_id=biller.id,
        name="Electricity",
        min_amount=Money("1.00"),
        max_amount=Money("10000.00"),
    )
    session.add(service)
    await session.flush()
    session.add(
        FeeRuleModel(
            service_id=service.id,
            fee_type=FeeType.FIXED,
            fixed_amount=Money("2.50"),
        )
    )
    session.add_all(
        [
            LimitConfigModel(
                verification_level="basic",
                daily_limit=Money("5000.00"),
                min_payment=Money("5.00"),
                max_payment=Money("10000.00"),
            ),
            LimitConfigModel(
                verification_level="verified",
                daily_limit=Money("30000.00"),
                min_payment=Money("5.00"),
                max_payment=Money("10000.00"),
            ),
        ]
    )
    await session.commit()
    return service


async def test_every_money_movement_has_complete_audit_record(nfr_db_session):
    session = nfr_db_session
    customer = _user(UserRole.CUSTOMER, "1")
    admin = _user(UserRole.ADMIN, "2")
    session.add_all([customer, admin])
    await session.flush()
    await create_for_user(session, customer.id)
    await top_up(
        session,
        customer.id,
        Money("1000.00"),
        description="Initial top-up",
    )
    service = await _seed_service(session)
    adapter = FakeBillerAdapter(
        payment_results=[
            BillerResult(
                outcome=BillerOutcome.CONFIRMED,
                biller_transaction_id="EC-TX-1",
            ),
            BillerResult(outcome=BillerOutcome.REFUSED, error_code="REJECTED"),
        ]
    )
    provider = FakeBillerProvider({"ELECTROCO": adapter})
    publisher = RecordingEventPublisher()
    fee_service = build_fee_service(session)
    token = create_token(customer.id, UserRole.CUSTOMER)

    for key, reference in (("idem-1", "BILL-1"), ("idem-2", "BILL-2")):
        await create_payment(
            session,
            token,
            PaymentCreateRequest(
                idempotency_key=key,
                service_id=service.id,
                bill_reference=reference,
                fields={"meter_number": "10000001"},
                amount=Money("350.00"),
            ),
            biller_provider=provider,
            publisher=publisher,
            fee_service=fee_service,
            fraud_chain=ScriptedFraudChain(),
        )

    admin_service = FeeAdminService(
        rules=SqlFeeRuleRepository(session),
        limits=SqlLimitConfigRepository(session),
        audit=AuditLogService(session),
    )
    await admin_service.update_limits(
        actor_id=admin.id,
        verification_level="basic",
        daily_limit=Money("6000.00"),
        min_payment=Money("5.00"),
        max_payment=Money("10000.00"),
    )
    await session.commit()

    ledger_count = await session.scalar(
        select(func.count()).select_from(LedgerEntry)
    )
    audits = list((await session.scalars(select(AuditLog))).all())

    assert ledger_count == len(audits)
    for audit in audits:
        assert audit.actor_id is not None
        assert audit.created_at is not None
        assert audit.reason is not None and audit.reason.strip()
        assert len(audit.reason) <= 255
