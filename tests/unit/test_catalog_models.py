from __future__ import annotations

import uuid

import pytest
from sqlalchemy import Uuid, create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.biller_catalog.domain.catalog import Biller, BillerService, ServiceField
from src.biller_catalog.models import BillerModel, BillerServiceModel, ServiceFieldModel
from src.core.database import Base
from src.shared.money import Money

pytestmark = pytest.mark.unit

TABLES = [
    BillerModel.__table__,
    BillerServiceModel.__table__,
    ServiceFieldModel.__table__,
]

@pytest.fixture
def engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine, tables=TABLES)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(engine, tables=TABLES)
        engine.dispose()

def add_biller(session: Session, code: str = "ELECTROCO") -> BillerModel:
    biller = BillerModel(code=code, name="ElectroCo", protocol="REST")
    session.add(biller)
    session.flush()
    return biller

def test_tables_have_the_names_other_modules_rely_on(engine):
    names = set(inspect(engine).get_table_names())

    assert {"billers", "biller_services", "service_fields"} <= names


def test_biller_services_id_is_a_uuid_primary_key():
    """Fees points its fee_rules.service_id foreign key at this column."""
    column = BillerServiceModel.__table__.c.id

    assert column.primary_key
    assert isinstance(column.type, Uuid)

def test_biller_services_has_the_columns_of_the_er_diagram(engine):
    columns = {c["name"] for c in inspect(engine).get_columns("biller_services")}

    assert columns == {
        "id",
        "biller_id",
        "name",
        "min_amount",
        "max_amount",
        "is_active",
        "has_inquiry",
    }

def test_foreign_keys_follow_the_er_diagram():
    service_fk = {fk.target_fullname for fk in BillerServiceModel.__table__.foreign_keys}
    field_fk = {fk.target_fullname for fk in ServiceFieldModel.__table__.foreign_keys}

    assert service_fk == {"billers.id"}
    assert field_fk == {"biller_services.id"}

def test_omitted_flags_default_to_true(engine):
    with Session(engine) as session:
        biller = add_biller(session)
        service = BillerServiceModel(
            biller_id=biller.id,
            name="Electricity bill",
            min_amount=Money("5.00"),
            max_amount=Money("10000.00"),
        )
        session.add(service)
        session.flush()
        field = ServiceFieldModel(
            service_id=service.id, field_name="meter_number", field_label="Meter number"
        )
        session.add(field)
        session.commit()

        assert biller.is_active is True
        assert service.is_active is True
        assert service.has_inquiry is True
        assert field.is_required is True
        assert field.validation_pattern is None


def test_biller_code_is_unique(engine):
    with Session(engine) as session:
        add_biller(session, "ELECTROCO")
        session.commit()
        with pytest.raises(IntegrityError):
            add_biller(session, "ELECTROCO")

def test_rows_convert_to_domain_objects(engine):
    with Session(engine) as session:
        biller = add_biller(session)
        service = BillerServiceModel(
            biller_id=biller.id,
            name="Mobile top-up",
            min_amount=Money("5.00"),
            max_amount=Money("1000.00"),
            has_inquiry=False,
        )
        session.add(service)
        session.flush()
        field = ServiceFieldModel(
            service_id=service.id,
            field_name="phone_number",
            field_label="Phone number",
            validation_pattern=r"01[0125]\d{8}",
        )
        session.add(field)
        session.commit()
        session.expire_all()

        assert biller.to_domain() == Biller("ELECTROCO", "ElectroCo", "REST")
        assert service.to_domain() == BillerService(
            "Mobile top-up", Money("5.00"), Money("1000.00"), has_inquiry=False
        )
        assert field.to_domain() == ServiceField(
            "phone_number", "Phone number", True, r"01[0125]\d{8}"
        )

def test_ids_are_generated_uuids(engine):
    with Session(engine) as session:
        biller = add_biller(session)

        assert isinstance(biller.id, uuid.UUID)
