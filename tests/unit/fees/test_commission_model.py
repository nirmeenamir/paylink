"""The commissions table (ER diagram, ADR-003: owned by Fees).

A commission row is written once per agent payment when it reaches Completed.
Only one commission per payment (UNIQUE payment_id).
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.biller_catalog.models import BillerModel, BillerServiceModel
from src.core.database import Base
from src.fees.models import CommissionModel
from src.identity.models import User
from src.payment.models import Payment
from src.shared.money import Money

pytestmark = pytest.mark.unit

TABLES = [
    BillerModel.__table__,
    BillerServiceModel.__table__,
    User.__table__,
    Payment.__table__,
    CommissionModel.__table__,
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


@pytest.fixture
def ids(engine) -> dict[str, uuid.UUID]:
    with Session(engine) as session:
        customer = User(
            full_name="Customer",
            phone="01000000001",
            email="customer@example.org",
            password_hash="not-used",
        )
        agent = User(
            full_name="Agent",
            phone="01000000002",
            email="agent@example.org",
            password_hash="not-used",
        )
        biller = BillerModel(code="ELECTROCO", name="ElectroCo", protocol="REST")
        session.add_all([customer, agent, biller])
        session.flush()
        service = BillerServiceModel(
            biller_id=biller.id,
            name="Electricity",
            min_amount=Money("1.00"),
            max_amount=Money("10000.00"),
        )
        session.add(service)
        session.flush()
        payment = Payment(
            reference="PL-COMM-0001",
            idempotency_key="idem-comm-0001",
            customer_id=customer.id,
            agent_id=agent.id,
            service_id=service.id,
            bill_reference="METER-1",
            amount=Money("350.00"),
            fee_amount=Money("2.50"),
            total_amount=Money("352.50"),
        )
        session.add(payment)
        session.commit()
        return {"payment": payment.id, "agent": agent.id}


def commission(**overrides) -> CommissionModel:
    values = {
        "payment_id": uuid.uuid4(),
        "agent_id": uuid.uuid4(),
        "amount": Money("1.00"),
        "rate": Decimal("0.4000"),
    }
    values.update(overrides)
    return CommissionModel(**values)


def test_table_has_the_name_other_modules_rely_on(engine):
    assert "commissions" in inspect(engine).get_table_names()


def test_commissions_has_the_columns_of_the_er_diagram(engine):
    columns = {c["name"] for c in inspect(engine).get_columns("commissions")}
    assert columns == {"id", "payment_id", "agent_id", "amount", "rate"}


def test_payment_id_points_at_payments(engine):
    foreign_keys = inspect(engine).get_foreign_keys("commissions")
    assert any(
        fk["constrained_columns"] == ["payment_id"] and fk["referred_table"] == "payments"
        for fk in foreign_keys
    )


def test_agent_id_points_at_users(engine):
    foreign_keys = inspect(engine).get_foreign_keys("commissions")
    assert any(
        fk["constrained_columns"] == ["agent_id"] and fk["referred_table"] == "users"
        for fk in foreign_keys
    )


def test_rate_column_holds_four_decimals():
    column = CommissionModel.__table__.c.rate
    assert (column.type.precision, column.type.scale) == (5, 4)


def test_a_valid_row_is_saved(engine, ids):
    with Session(engine) as session:
        session.add(commission(payment_id=ids["payment"], agent_id=ids["agent"]))
        session.commit()


def test_a_payment_has_only_one_commission(engine, ids):
    with Session(engine) as session:
        session.add_all(
            [
                commission(payment_id=ids["payment"], agent_id=ids["agent"]),
                commission(payment_id=ids["payment"], agent_id=ids["agent"]),
            ]
        )
        with pytest.raises(IntegrityError):
            session.commit()


@pytest.mark.parametrize(
    "row",
    [
        lambda: commission(amount=Money("-0.01")),
        lambda: commission(rate=Decimal("1.5000")),
        lambda: commission(rate=Decimal("-0.5000")),
        lambda: commission(payment_id=None),
        lambda: commission(agent_id=None),
    ],
    ids=[
        "negative-amount",
        "rate-over-one",
        "rate-negative",
        "missing-payment",
        "missing-agent",
    ],
)
def test_the_database_rejects_invalid_rows(engine, row):
    with Session(engine) as session:
        session.add(row())
        with pytest.raises(IntegrityError):
            session.commit()
