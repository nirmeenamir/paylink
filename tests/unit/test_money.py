from __future__ import annotations

from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import Numeric, create_engine, inspect
from sqlalchemy.orm import Mapped, Session, mapped_column
from sqlalchemy.pool import StaticPool

from src.core.config import BusinessConfig
from src.core.database import Base
from src.shared.money import Money, MoneyType

pytestmark = pytest.mark.unit


class _MoneyModel(Base):
    __tablename__ = "test_money_values"

    id: Mapped[int] = mapped_column(primary_key=True)
    amount: Mapped[Money] = mapped_column(MoneyType(), nullable=False)


class _MoneyPayload(BaseModel):
    amount: Money


class _NonNegativeMoneyPayload(BaseModel):
    amount: Money = Field(ge=0)


def test_constructs_from_string_decimal_and_int():
    assert Money("350") == Money("350.00")
    assert Money(Decimal("350.00")) == Money("350.00")
    assert Money(35) == Money("35.00")
    assert str(Money("350")) == "350.00"


def test_rejects_floats_bools_and_non_finite_values():
    with pytest.raises(TypeError):
        Money(1.5)
    with pytest.raises(TypeError):
        Money(True)
    with pytest.raises(ValueError):
        Money("NaN")
    with pytest.raises(ValueError):
        Money("Infinity")
    with pytest.raises(ValueError):
        Money("not money")


def test_quantizes_half_up_to_two_places():
    assert Money("1.005") == Money("1.01")
    assert Money("2.675") == Money("2.68")
    assert Money("-1.005") == Money("-1.01")
    assert str(Money("-0.001")) == "0.00"


def test_enforces_decimal_18_2_range():
    assert Money(Money.MAX_AMOUNT) == Money("9999999999999999.99")
    assert Money(Money.MIN_AMOUNT) == Money("-9999999999999999.99")
    with pytest.raises(ValueError):
        Money("10000000000000000.00")
    with pytest.raises(ValueError):
        Money("-10000000000000000.00")


def test_is_immutable():
    amount = Money("1.00")

    with pytest.raises(FrozenInstanceError):
        amount.amount = Decimal("2.00")


def test_supports_signed_ledger_arithmetic():
    assert Money("1.00") + Money("2.00") == Money("3.00")
    assert Money("1.00") + Decimal("2.00") == Money("3.00")
    assert Decimal("1.00") + Money("2.00") == Money("3.00")
    assert Money("10.00") - Decimal("2.50") == Money("7.50")
    assert Decimal("10.00") - Money("2.50") == Money("7.50")
    assert -Money("2.50") == Money("-2.50")
    assert abs(Money("-2.50")) == Money("2.50")
    assert +Money("2.50") == Money("2.50")


def test_multiplies_and_divides_by_rates():
    assert Money("100.00") * Decimal("0.015") == Money("1.50")
    assert Decimal("0.015") * Money("100.00") == Money("1.50")
    assert Money("1.00") * 3 == Money("3.00")
    assert Money("10.00") / 4 == Money("2.50")
    assert Money("10.00") / Money("2.00") == Decimal("5")
    assert 10 / Money("4.00") == Decimal("2.5")
    with pytest.raises(TypeError):
        Money("10.00") * Money("2.00")
    with pytest.raises(ZeroDivisionError):
        Money("10.00") / 0


def test_compares_with_numbers():
    assert Money("1.00") < Money("2.00")
    assert Money("1.00") <= Decimal("1.00")
    assert Money("2.00") > 1
    assert Money("2.00") >= Decimal("2.00")
    assert Money("1.00") == Decimal("1")
    assert Money("1.00") != Decimal("2.00")
    assert len({Money("1.00"), Money("1.00"), Decimal("1.00")}) == 1
    assert Money("1.00") != "1.00"


def test_converts_to_and_from_piasters():
    assert Money.from_piasters(35000) == Money("350.00")
    assert Money("350.00").to_piasters() == 35000
    assert Money("-1.25").to_piasters() == -125
    with pytest.raises(TypeError):
        Money.from_piasters(1.5)
    with pytest.raises(TypeError):
        Money.from_piasters(True)


def test_pydantic_parses_strings_decimals_and_ints():
    assert _MoneyPayload(amount="350.00").amount == Money("350.00")
    assert _MoneyPayload(amount=Decimal("1.005")).amount == Money("1.01")
    assert _MoneyPayload(amount=35).amount == Money("35.00")


def test_pydantic_rejects_floats():
    with pytest.raises(ValidationError):
        _MoneyPayload(amount=1.5)


def test_pydantic_serializes_as_two_decimal_string():
    payload = _MoneyPayload(amount=Money("350"))

    assert payload.model_dump() == {"amount": "350.00"}
    assert payload.model_dump_json() == '{"amount":"350.00"}'


def test_pydantic_json_round_trip():
    assert _MoneyPayload.model_validate_json('{"amount": "10.25"}').amount == Money("10.25")
    assert _MoneyPayload.model_validate_json('{"amount": 10}').amount == Money("10.00")

    with pytest.raises(ValidationError):
        _MoneyPayload.model_validate_json('{"amount": 10.25}')


def test_pydantic_field_constraints_use_money_comparisons():
    assert _NonNegativeMoneyPayload(amount="0").amount == Money.zero()

    with pytest.raises(ValidationError):
        _NonNegativeMoneyPayload(amount="-0.01")


def test_config_money_fields_are_money():
    config = BusinessConfig()

    assert isinstance(config.limits.basic_daily_limit, Money)
    assert isinstance(config.limits.verified_daily_limit, Money)
    assert isinstance(config.limits.min_payment, Money)
    assert isinstance(config.limits.max_payment, Money)
    assert isinstance(config.fees.electricity_water.amount, Money)
    assert isinstance(config.fees.mobile_topup.min_fee, Money)
    assert isinstance(config.fees.internet.threshold, Money)
    assert isinstance(config.fees.internet.low_fee, Money)
    assert isinstance(config.fees.internet.high_fee, Money)
    assert isinstance(config.fees.promotion_fee, Money)
    assert isinstance(config.fees.mobile_topup.percentage, Decimal)
    assert isinstance(config.commission.rate, Decimal)


def test_config_parses_money_from_environment(monkeypatch):
    monkeypatch.setenv("PAYLINK_LIMITS__MIN_PAYMENT", "7.50")

    config = BusinessConfig()

    assert config.limits.min_payment == Money("7.50")


def test_config_rejects_non_egp_currency(monkeypatch):
    monkeypatch.setenv("PAYLINK_MONEY__CURRENCY", "USD")

    with pytest.raises(ValidationError):
        BusinessConfig()


@pytest.fixture
def money_engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _MoneyModel.__table__.create(engine)
    try:
        yield engine
    finally:
        _MoneyModel.__table__.drop(engine)
        engine.dispose()


def test_sqlalchemy_round_trip(money_engine):
    with Session(money_engine) as session:
        row = _MoneyModel(amount=Money("350.005"))
        session.add(row)
        session.commit()

        loaded = session.get(_MoneyModel, row.id)

    assert loaded is not None
    assert isinstance(loaded.amount, Money)
    assert loaded.amount == Money("350.01")


def test_sqlalchemy_type_is_numeric_18_2(money_engine):
    columns = {
        column["name"]: column
        for column in inspect(money_engine).get_columns("test_money_values")
    }
    column_type = columns["amount"]["type"]

    assert isinstance(column_type, Numeric)
    assert column_type.precision == 18
    assert column_type.scale == 2


def test_money_type_converts_at_the_edges():
    money_type = MoneyType()

    assert money_type.process_bind_param(Money("1.005"), None) == Decimal("1.01")
    assert money_type.process_bind_param(None, None) is None
    assert money_type.process_result_value(Decimal("1.005"), None) == Money("1.01")
    assert money_type.process_result_value(None, None) is None
    assert money_type.python_type is Money
