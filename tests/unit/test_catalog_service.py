
from __future__ import annotations

import uuid

import httpx2 as httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.biller_catalog import service
from src.biller_catalog.models import BillerModel, BillerServiceModel, ServiceFieldModel
from src.biller_catalog.routes import catalog_router
from src.biller_catalog.schema import (
    BillerCreate,
    BillerUpdate,
    FieldCreate,
    ServiceCreate,
    ServiceUpdate,
)
from src.biller_catalog.seed import SEED_BILLERS, seed_catalog
from src.core.database import Base
from src.core.model_registry import load_models
from src.identity.dependency import get_session
from src.identity.models import UserRole
from src.identity.security import create_token
from src.shared.audit import AuditLog
from src.shared.error_handlers import register_error_handlers
from src.shared.errors import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    UnprocessableEntityError,
)
from src.shared.money import Money

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

load_models()

ADMIN_ID = uuid.uuid4()
ADMIN = create_token(ADMIN_ID, UserRole.ADMIN)
CUSTOMER = create_token(uuid.uuid4(), UserRole.CUSTOMER)

@pytest_asyncio.fixture
async def maker():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()

@pytest_asyncio.fixture
async def session(maker):
    async with maker() as db_session:
        yield db_session

def electric_service(**overrides) -> ServiceCreate:
    values = {
        "name": "Electricity bill",
        "min_amount": Money("5.00"),
        "max_amount": Money("10000.00"),
        "fields": [
            FieldCreate(
                field_name="meter_number",
                field_label="Meter number",
                validation_pattern=r"\d{8}",
            )
        ],
    }
    values.update(overrides)
    return ServiceCreate(**values)

async def new_biller(session: AsyncSession, code: str = "ELECTROCO") -> None:
    await service.create_biller(
        session, BillerCreate(code=code, name="Name", protocol="REST"), token=ADMIN
    )

async def audit_actions(session: AsyncSession) -> list[str]:
    rows = await session.scalars(select(AuditLog).order_by(AuditLog.created_at))
    return [row.action for row in rows]

# --- billers -----------------------------------------------------------------

async def test_admin_creates_a_biller_and_it_is_audited(session):
    biller = await service.create_biller(
        session, BillerCreate(code="NEWCO", name="NewCo", protocol="REST"), token=ADMIN
    )

    assert biller.code == "NEWCO"
    assert biller.is_active is True
    log = (await session.scalars(select(AuditLog))).one()
    assert log.action == "BILLER_CREATED"
    assert log.actor_id == ADMIN_ID

async def test_customer_cannot_create_a_biller(session):
    with pytest.raises(ForbiddenError):
        await service.create_biller(
            session, BillerCreate(code="NEWCO", name="NewCo", protocol="REST"), token=CUSTOMER
        )

async def test_invalid_token_is_unauthorized(session):
    with pytest.raises(UnauthorizedError):
        await service.list_billers(session, token="not-a-token")

async def test_biller_with_an_invalid_code_is_rejected(session):
    with pytest.raises(UnprocessableEntityError) as error:
        await service.create_biller(
            session, BillerCreate(code="bad code", name="X", protocol="REST"), token=ADMIN
        )

    assert error.value.code == "INVALID_BILLER"

async def test_duplicate_biller_code_is_a_conflict(session):
    await new_biller(session)

    with pytest.raises(ConflictError) as error:
        await new_biller(session)

    assert error.value.code == "BILLER_CODE_EXISTS"

async def test_biller_can_be_edited(session):
    await new_biller(session)

    biller = await service.update_biller(
        session, "ELECTROCO", BillerUpdate(name="ElectroCo Egypt"), token=ADMIN
    )

    assert biller.name == "ElectroCo Egypt"
    assert "BILLER_UPDATED" in await audit_actions(session)

async def test_customers_see_only_active_billers_but_admin_can_see_all(session):
    await new_biller(session, "ELECTROCO")
    await new_biller(session, "AQUACO")
    await service.set_biller_active(session, "AQUACO", False, token=ADMIN, reason="maintenance")

    customer_view = await service.list_billers(session, token=CUSTOMER)
    admin_view = await service.list_billers(session, token=ADMIN, include_inactive=True)
    customer_asking_for_all = await service.list_billers(
        session, token=CUSTOMER, include_inactive=True
    )

    assert [b.code for b in customer_view] == ["ELECTROCO"]
    assert [b.code for b in admin_view] == ["AQUACO", "ELECTROCO"]
    assert [b.code for b in customer_asking_for_all] == ["ELECTROCO"]

async def test_disabling_a_biller_is_audited_with_its_reason(session):
    await new_biller(session)

    biller = await service.set_biller_active(
        session, "ELECTROCO", False, token=ADMIN, reason="biller outage"
    )

    assert biller.is_active is False
    log = (await session.scalars(select(AuditLog).where(AuditLog.action == "BILLER_DISABLED"))).one()
    assert log.reason == "biller outage"

async def test_disabling_twice_is_a_conflict(session):
    await new_biller(session)
    await service.set_biller_active(session, "ELECTROCO", False, token=ADMIN, reason="x")

    with pytest.raises(ConflictError):
        await service.set_biller_active(session, "ELECTROCO", False, token=ADMIN, reason="x")

async def test_unknown_biller_is_not_found(session):
    with pytest.raises(NotFoundError):
        await service.update_biller(session, "NOPE", BillerUpdate(name="X"), token=ADMIN)

# --- services and fields --------------------------------------------------------

async def test_admin_adds_a_service_with_its_fields(session):
    await new_biller(session)

    created = await service.create_service(session, "ELECTROCO", electric_service(), token=ADMIN)

    assert created.biller_code == "ELECTROCO"
    assert created.min_amount == Money("5.00")
    assert created.has_inquiry is True
    assert [f.field_name for f in created.fields] == ["meter_number"]
    assert "SERVICE_CREATED" in await audit_actions(session)

@pytest.mark.parametrize(
    "overrides",
    [
        {"min_amount": Money("100.00"), "max_amount": Money("50.00")},
        {"name": " "},
        {
            "fields": [
                FieldCreate(field_name="a", field_label="A", validation_pattern="([0-9"),
            ]
        },
        {
            "fields": [
                FieldCreate(field_name="a", field_label="A"),
                FieldCreate(field_name="a", field_label="A again"),
            ]
        },
    ],
    ids=["min-above-max", "blank-name", "bad-regex", "duplicate-field"],
)
async def test_invalid_service_is_rejected_and_nothing_is_saved(session, overrides):
    await new_biller(session)

    with pytest.raises(UnprocessableEntityError):
        await service.create_service(
            session, "ELECTROCO", electric_service(**overrides), token=ADMIN
        )

    assert (await session.scalars(select(BillerServiceModel))).all() == []

async def test_service_amounts_can_be_edited(session):
    await new_biller(session)
    created = await service.create_service(session, "ELECTROCO", electric_service(), token=ADMIN)

    updated = await service.update_service(
        session, created.id, ServiceUpdate(max_amount=Money("5000.00")), token=ADMIN
    )

    assert updated.max_amount == Money("5000.00")
    assert updated.min_amount == Money("5.00")

async def test_service_edit_cannot_break_the_range(session):
    await new_biller(session)
    created = await service.create_service(session, "ELECTROCO", electric_service(), token=ADMIN)

    with pytest.raises(UnprocessableEntityError):
        await service.update_service(
            session, created.id, ServiceUpdate(min_amount=Money("20000.00")), token=ADMIN
        )

async def test_customers_do_not_see_disabled_services_or_billers(session):
    await new_biller(session)
    created = await service.create_service(session, "ELECTROCO", electric_service(), token=ADMIN)
    await service.set_service_active(session, created.id, False, token=ADMIN, reason="paused")

    customer = await service.list_services(session, "ELECTROCO", token=CUSTOMER)
    admin = await service.list_services(session, "ELECTROCO", token=ADMIN)
    assert customer == []
    assert [s.id for s in admin] == [created.id]

    await service.set_biller_active(session, "ELECTROCO", False, token=ADMIN, reason="outage")
    with pytest.raises(NotFoundError):
        await service.list_services(session, "ELECTROCO", token=CUSTOMER)

async def test_field_can_be_added_once(session):
    await new_biller(session)
    created = await service.create_service(
        session, "ELECTROCO", electric_service(fields=[]), token=ADMIN
    )
    field = FieldCreate(field_name="note", field_label="Note", is_required=False)

    added = await service.add_field(session, created.id, field, token=ADMIN)

    assert added.field_name == "note"
    with pytest.raises(ConflictError) as error:
        await service.add_field(session, created.id, field, token=ADMIN)
    assert error.value.code == "FIELD_EXISTS"

# --- what Payment asks ------------------------------------------------------------

async def test_get_payable_service_returns_rules_and_fields(session):
    await new_biller(session)
    created = await service.create_service(session, "ELECTROCO", electric_service(), token=ADMIN)

    payable = await service.get_payable_service(session, created.id)

    assert payable.biller_code == "ELECTROCO"
    assert payable.service.accepts(Money("350.00"))
    assert [f.field_name for f in payable.fields] == ["meter_number"]

async def test_disabled_service_or_biller_cannot_be_paid(session):
    await new_biller(session)
    created = await service.create_service(session, "ELECTROCO", electric_service(), token=ADMIN)

    await service.set_service_active(session, created.id, False, token=ADMIN, reason="x")
    with pytest.raises(ConflictError) as error:
        await service.get_payable_service(session, created.id)
    assert error.value.code == "SERVICE_DISABLED"

    await service.set_service_active(session, created.id, True, token=ADMIN, reason="x")
    await service.set_biller_active(session, "ELECTROCO", False, token=ADMIN, reason="x")
    with pytest.raises(ConflictError):
        await service.get_payable_service(session, created.id)

async def test_unknown_service_is_not_found(session):
    with pytest.raises(NotFoundError):
        await service.get_payable_service(session, uuid.uuid4())

async def test_check_payment_input_accepts_good_input(session):
    await new_biller(session)
    created = await service.create_service(session, "ELECTROCO", electric_service(), token=ADMIN)
    payable = await service.get_payable_service(session, created.id)

    service.check_payment_input(payable, Money("350.00"), {"meter_number": "10000001"})

async def test_check_payment_input_rejects_a_bad_amount(session):
    await new_biller(session)
    created = await service.create_service(session, "ELECTROCO", electric_service(), token=ADMIN)
    payable = await service.get_payable_service(session, created.id)

    with pytest.raises(BadRequestError) as error:
        service.check_payment_input(payable, Money("4.99"), {"meter_number": "10000001"})

    assert error.value.code == "AMOUNT_NOT_ALLOWED"
    assert error.value.details == {"min_amount": "5.00", "max_amount": "10000.00"}

async def test_check_payment_input_lists_the_bad_fields(session):
    await new_biller(session)
    created = await service.create_service(session, "ELECTROCO", electric_service(), token=ADMIN)
    payable = await service.get_payable_service(session, created.id)

    with pytest.raises(UnprocessableEntityError) as error:
        service.check_payment_input(payable, Money("350.00"), {"meter_number": "123"})

    assert error.value.code == "INVALID_INPUT_FIELDS"
    assert error.value.details == [{"field": "meter_number", "problem": "INVALID_FIELD"}]

# --- seed ----------------------------------------------------------------------------

async def test_seed_adds_the_four_billers(session):
    added = await seed_catalog(session)

    codes = (await session.scalars(select(BillerModel.code).order_by(BillerModel.code))).all()
    assert added == 4
    assert codes == ["AQUACO", "ELECTROCO", "NETCO", "TOPUPNET"]
    assert len((await session.scalars(select(BillerServiceModel))).all()) == 4
    assert len((await session.scalars(select(ServiceFieldModel))).all()) == 4

async def test_seed_can_run_again_without_duplicates(session):
    await seed_catalog(session)

    assert await seed_catalog(session) == 0
    assert len((await session.scalars(select(BillerModel))).all()) == 4

async def test_seed_does_not_overwrite_an_admin_edit(session):
    await seed_catalog(session)
    await service.update_biller(session, "ELECTROCO", BillerUpdate(name="Edited"), token=ADMIN)

    await seed_catalog(session)

    biller = await session.scalar(select(BillerModel).where(BillerModel.code == "ELECTROCO"))
    assert biller.name == "Edited"

async def test_seeded_top_up_has_no_inquiry_and_a_phone_rule(session):
    await seed_catalog(session)
    top_up = (await service.list_services(session, "TOPUPNET", token=CUSTOMER))[0]

    assert top_up.has_inquiry is False
    assert top_up.fields[0].field_name == "phone_number"
    service_domain = next(s for b, s, f in SEED_BILLERS if b.code == "TOPUPNET")
    assert service_domain.has_inquiry is False

async def test_seeded_internet_service_has_an_account_number_field(session):
    await seed_catalog(session)

    internet = (await service.list_services(session, "NETCO", token=CUSTOMER))[0]

    assert internet.name == "Internet bill"
    assert internet.has_inquiry is True
    assert [f.field_name for f in internet.fields] == ["account_number"]

async def test_seeded_fields_match_what_the_adapters_expect(session):
    await seed_catalog(session)

    names = {
        code: [f.field_name for f in (await service.list_services(session, code, token=CUSTOMER))[0].fields]
        for code in ("ELECTROCO", "AQUACO", "TOPUPNET")
    }

    assert names == {
        "ELECTROCO": ["meter_number"],
        "AQUACO": ["subscriber_code"],
        "TOPUPNET": ["phone_number"],
    }

# --- API ---------------------------------------------------------------------------------

@pytest_asyncio.fixture
async def client(maker):
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(catalog_router)

    async def override_session():
        async with maker() as db_session:
            yield db_session

    app.dependency_overrides[get_session] = override_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as api:
        api.app = app
        yield api


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}

async def test_api_requires_a_token(client):
    assert (await client.get("/billers")).status_code == 401

async def test_api_admin_creates_a_biller_and_customer_lists_it(client):
    created = await client.post(
        "/billers",
        json={"code": "NEWCO", "name": "NewCo", "protocol": "REST"},
        headers=auth(ADMIN),
    )
    listed = await client.get("/billers", headers=auth(CUSTOMER))

    assert created.status_code == 201
    assert created.json() == {
        "code": "NEWCO",
        "name": "NewCo",
        "protocol": "REST",
        "is_active": True,
    }
    assert [b["code"] for b in listed.json()] == ["NEWCO"]

async def test_api_customer_cannot_create_a_biller(client):
    response = await client.post(
        "/billers",
        json={"code": "NEWCO", "name": "NewCo", "protocol": "REST"},
        headers=auth(CUSTOMER),
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"

async def test_api_invalid_biller_code_is_422(client):
    response = await client.post(
        "/billers",
        json={"code": "bad code", "name": "NewCo", "protocol": "REST"},
        headers=auth(ADMIN),
    )

    assert response.status_code == 422

async def test_api_service_with_fields_and_customer_view(client):
    await client.post(
        "/billers",
        json={"code": "ELECTROCO", "name": "ElectroCo", "protocol": "REST"},
        headers=auth(ADMIN),
    )

    created = await client.post(
        "/billers/ELECTROCO/services",
        json={
            "name": "Electricity bill",
            "min_amount": "5.00",
            "max_amount": "10000.00",
            "fields": [
                {
                    "field_name": "meter_number",
                    "field_label": "Meter number",
                    "validation_pattern": "\\d{8}",
                }
            ],
        },
        headers=auth(ADMIN),
    )
    listed = await client.get("/billers/ELECTROCO/services", headers=auth(CUSTOMER))

    assert created.status_code == 201
    body = listed.json()[0]
    assert body["min_amount"] == "5.00"
    assert body["has_inquiry"] is True
    assert body["fields"][0]["field_name"] == "meter_number"


async def test_api_disable_service_needs_a_reason(client):
    await client.post(
        "/billers",
        json={"code": "ELECTROCO", "name": "ElectroCo", "protocol": "REST"},
        headers=auth(ADMIN),
    )
    created = await client.post(
        "/billers/ELECTROCO/services",
        json={"name": "Electricity bill", "min_amount": "5.00", "max_amount": "10000.00"},
        headers=auth(ADMIN),
    )
    service_id = created.json()["id"]

    no_reason = await client.post(
        f"/services/{service_id}/disable", json={}, headers=auth(ADMIN)
    )
    disabled = await client.post(
        f"/services/{service_id}/disable", json={"reason": "paused"}, headers=auth(ADMIN)
    )

    assert no_reason.status_code == 422
    assert disabled.status_code == 200
    assert disabled.json()["is_active"] is False

async def test_api_documents_the_eleven_catalog_endpoints(client):
    schema = (await client.get("/openapi.json")).json()
    operations = [
        (method, path)
        for path, methods in schema["paths"].items()
        for method in methods
    ]

    assert len(operations) == 11
