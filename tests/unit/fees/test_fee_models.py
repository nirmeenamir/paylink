"""The fee_rules and limit_configs tables (ER diagram, ADR-003: owned by Fees)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.biller_catalog.models import BillerModel, BillerServiceModel
from src.core.database import Base
from src.fees.models import FeeRuleModel, FeeType, LimitConfigModel
from src.shared.money import Money

pytestmark = pytest.mark.unit

TABLES = [
    BillerModel.__table__,
    BillerServiceModel.__table__,
    FeeRuleModel.__table__,
    LimitConfigModel.__table__,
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


def rule(**overrides) -> FeeRuleModel:
    values = {
        "service_id": uuid.uuid4(),
        "fee_type": FeeType.FIXED,
        "fixed_amount": Money("2.50"),
    }
    values.update(overrides)
    return FeeRuleModel(**values)


def limit(**overrides) -> LimitConfigModel:
    values = {
        "verification_level": "basic",
        "daily_limit": Money("5000.00"),
        "min_payment": Money("5.00"),
        "max_payment": Money("10000.00"),
    }
    values.update(overrides)
    return LimitConfigModel(**values)


def test_tables_have_the_names_other_modules_rely_on(engine):
    names = set(inspect(engine).get_table_names())
    assert {"fee_rules", "limit_configs"} <= names


def test_fee_rules_has_the_columns_of_the_er_diagram(engine):
    columns = {c["name"] for c in inspect(engine).get_columns("fee_rules")}
    assert columns == {
        "id",
        "service_id",
        "fee_type",
        "fixed_amount",
        "percentage",
        "min_fee",
        "tier_threshold",
        "tier_low_fee",
        "tier_high_fee",
        "promo_start",
        "promo_end",
    }


def test_limit_configs_has_the_columns_of_the_er_diagram(engine):
    columns = {c["name"] for c in inspect(engine).get_columns("limit_configs")}
    assert columns == {"id", "verification_level", "daily_limit", "min_payment", "max_payment"}


def test_fee_rules_service_id_points_at_biller_services(engine):
    foreign_keys = inspect(engine).get_foreign_keys("fee_rules")
    assert any(
        fk["constrained_columns"] == ["service_id"] and fk["referred_table"] == "biller_services"
        for fk in foreign_keys
    )


def test_percentage_column_holds_two_decimals_up_to_100():
    column = FeeRuleModel.__table__.c.percentage
    assert (column.type.precision, column.type.scale) == (5, 2)


def test_a_valid_row_is_saved(engine):
    with Session(engine) as session:
        session.add_all([rule(), limit()])
        session.commit()


@pytest.mark.parametrize("percentage", ["0.00", "100.00"])
def test_percentage_edges_are_allowed(engine, percentage):
    with Session(engine) as session:
        session.add(
            rule(
                fee_type=FeeType.PERCENTAGE,
                fixed_amount=None,
                percentage=Decimal(percentage),
                min_fee=Money("1.00"),
            )
        )
        session.commit()


def test_a_service_has_only_one_fee_rule(engine):
    service_id = uuid.uuid4()
    with Session(engine) as session:
        session.add_all([rule(service_id=service_id), rule(service_id=service_id)])
        with pytest.raises(IntegrityError):
            session.commit()


def test_a_level_has_only_one_limit_config(engine):
    with Session(engine) as session:
        session.add_all([limit(), limit()])
        with pytest.raises(IntegrityError):
            session.commit()


@pytest.mark.parametrize(
    "row",
    [
        lambda: rule(fee_type=FeeType.PERCENTAGE, percentage=Decimal("100.01")),
        lambda: rule(fee_type=FeeType.PERCENTAGE, percentage=Decimal("-0.01")),
        lambda: rule(promo_start=date(2026, 12, 31), promo_end=date(2026, 12, 1)),
        lambda: rule(promo_start=date(2026, 12, 1), promo_end=None),
        lambda: rule(promo_start=None, promo_end=date(2026, 12, 31)),
        lambda: limit(daily_limit=Money("0.00")),
        lambda: limit(min_payment=Money("0.00")),
        lambda: limit(min_payment=Money("500.00"), max_payment=Money("100.00")),
        lambda: limit(verification_level="gold"),
    ],
    ids=[
        "percentage-over-100",
        "percentage-negative",
        "promo-end-before-start",
        "promo-without-end",
        "promo-without-start",
        "zero-daily-limit",
        "zero-min-payment",
        "min-above-max",
        "unknown-level",
    ],
)
def test_the_database_rejects_invalid_rows(engine, row):
    with Session(engine) as session:
        session.add(row())
        with pytest.raises(IntegrityError):
            session.commit()
