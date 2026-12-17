"""Integration tests for the Fees admin API on a real database (FR-24, FR-25)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import httpx2 as httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from src.biller_catalog.models import BillerModel, BillerServiceModel
from src.core.database import Base, get_session
from src.core.model_registry import load_models
from src.fees.models import FeeRuleModel, FeeType, LimitConfigModel
from src.fees.routes import fees_router
from src.identity.models import UserRole
from src.identity.security import create_token
from src.shared.error_handlers import register_error_handlers
from src.shared.models import AuditLog
from src.shared.money import Money

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    load_models()
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncSession(bind=engine, expire_on_commit=False) as session:
            yield session
    finally:
        await engine.dispose()


def _client(session: AsyncSession) -> httpx.AsyncClient:
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(fees_router)

    async def override_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_session] = override_session
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    )


def _admin_header(admin_id: UUID) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(admin_id, UserRole.ADMIN)}"}


async def _seed_limits(session: AsyncSession) -> tuple[LimitConfigModel, LimitConfigModel]:
    basic = LimitConfigModel(
        id=uuid4(),
        verification_level="basic",
        daily_limit=Money("5000.00"),
        min_payment=Money("5.00"),
        max_payment=Money("10000.00"),
    )
    verified = LimitConfigModel(
        id=uuid4(),
        verification_level="verified",
        daily_limit=Money("30000.00"),
        min_payment=Money("5.00"),
        max_payment=Money("10000.00"),
    )
    session.add_all([basic, verified])
    await session.commit()
    return basic, verified


async def _seed_rule(session: AsyncSession) -> tuple[FeeRuleModel, BillerServiceModel]:
    biller = BillerModel(
        code=f"B{uuid4().hex[:6].upper()}",
        name="Integration Biller",
        protocol="REST",
    )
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
    rule = FeeRuleModel(
        id=uuid4(),
        service_id=service.id,
        fee_type=FeeType.FIXED,
        fixed_amount=Money("2.50"),
    )
    session.add(rule)
    await session.commit()
    return rule, service


async def test_patch_limits_saves_the_row_and_the_audit_log(db_session):
    basic, _verified = await _seed_limits(db_session)
    admin_id = uuid4()

    async with _client(db_session) as client:
        response = await client.patch(
            "/admin/fees/limits/basic",
            headers=_admin_header(admin_id),
            json={"daily_limit": "6000.00", "min_payment": "5.00", "max_payment": "10000.00"},
        )

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    row = await db_session.get(LimitConfigModel, basic.id)
    assert row.daily_limit == Money("6000.00")

    logs = (await db_session.scalars(select(AuditLog))).all()
    assert len(logs) == 1
    log = logs[0]
    assert log.action == "limit_config.updated"
    assert log.entity_type == "limit_config"
    assert log.entity_id == basic.id
    assert log.actor_id == admin_id
    assert "5000.00" in log.reason
    assert "6000.00" in log.reason


async def test_fee_rule_and_promotion_changes_save_and_audit(db_session):
    rule, service = await _seed_rule(db_session)
    admin_id = uuid4()
    headers = _admin_header(admin_id)

    async with _client(db_session) as client:
        rule_response = await client.patch(
            f"/admin/fees/services/{service.id}/rule",
            headers=headers,
            json={"fee_type": "percentage", "percentage": "1.50", "min_fee": "1.00"},
        )
        promotion_response = await client.put(
            f"/admin/fees/services/{service.id}/promotion",
            headers=headers,
            json={"start": "2026-12-01", "end": "2026-12-31"},
        )
        assert rule_response.status_code == promotion_response.status_code == 200

        row = await db_session.get(FeeRuleModel, rule.id)
        assert row.fee_type is FeeType.PERCENTAGE
        assert row.percentage == Decimal("1.50")
        assert row.min_fee == Money("1.00")
        assert row.promo_start == date(2026, 12, 1)
        assert row.promo_end == date(2026, 12, 31)

        clear_response = await client.delete(
            f"/admin/fees/services/{service.id}/promotion",
            headers=headers,
        )

    assert clear_response.status_code == 200
    row = await db_session.get(FeeRuleModel, rule.id)
    assert row.promo_start is None
    assert row.promo_end is None

    logs = (await db_session.scalars(select(AuditLog))).all()
    assert {log.action for log in logs} == {
        "fee_rule.updated",
        "fee_rule.promotion_set",
        "fee_rule.promotion_cleared",
    }
    assert all(log.entity_id == rule.id and log.actor_id == admin_id for log in logs)


async def test_invalid_limit_change_is_rejected_and_saves_nothing(db_session):
    basic, _verified = await _seed_limits(db_session)

    async with _client(db_session) as client:
        response = await client.patch(
            "/admin/fees/limits/basic",
            headers=_admin_header(uuid4()),
            json={"daily_limit": "31000.00", "min_payment": "5.00", "max_payment": "10000.00"},
        )

    assert response.status_code == 422
    assert response.json()["error"]["message"] == "a lower level cannot have a higher daily limit"
    row = await db_session.get(LimitConfigModel, basic.id)
    assert row.daily_limit == Money("5000.00")
    assert await db_session.scalar(select(func.count()).select_from(AuditLog)) == 0
