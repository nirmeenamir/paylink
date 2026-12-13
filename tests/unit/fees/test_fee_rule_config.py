"""FeeRuleConfig: one row of the fee_rules table, turned into a FeeRule."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from src.fees.domain.config import FeeRuleConfig
from src.fees.domain.fee_rule import FeeRule
from src.shared.money import Money

pytestmark = pytest.mark.unit

TODAY = date(2026, 12, 14)


def fixed(**overrides) -> FeeRuleConfig:
    values = {
        "id": uuid4(),
        "service_id": uuid4(),
        "fee_type": "fixed",
        "fixed_amount": Money("2.50"),
    }
    values.update(overrides)
    return FeeRuleConfig(**values)


def percentage(**overrides) -> FeeRuleConfig:
    values = {
        "id": uuid4(),
        "service_id": uuid4(),
        "fee_type": "percentage",
        # stored as a percent (1.50 means 1.5%), because the column is decimal(5,2)
        "percentage": Decimal("1.50"),
        "min_fee": Money("1.00"),
    }
    values.update(overrides)
    return FeeRuleConfig(**values)


def tiered(**overrides) -> FeeRuleConfig:
    values = {
        "id": uuid4(),
        "service_id": uuid4(),
        "fee_type": "tiered",
        "tier_threshold": Money("200.00"),
        "tier_low_fee": Money("2.00"),
        "tier_high_fee": Money("4.00"),
    }
    values.update(overrides)
    return FeeRuleConfig(**values)


def test_fixed_config_becomes_a_fixed_fee_rule():
    rule = fixed().to_rule()
    assert isinstance(rule, FeeRule)
    assert rule.calculate(Money("350"), on=TODAY) == Money("2.50")


def test_percentage_config_stores_percent_not_a_fraction():
    rule = percentage().to_rule()
    assert rule.calculate(Money("100"), on=TODAY) == Money("1.50")
    assert rule.calculate(Money("1000"), on=TODAY) == Money("15.00")


def test_percentage_config_applies_the_minimum_fee():
    assert percentage().to_rule().calculate(Money("50"), on=TODAY) == Money("1.00")


def test_tiered_config_becomes_a_tiered_fee_rule():
    rule = tiered().to_rule()
    assert rule.calculate(Money("150"), on=TODAY) == Money("2.00")
    assert rule.calculate(Money("250"), on=TODAY) == Money("4.00")


def test_promotion_dates_are_kept_in_the_rule():
    config = fixed(promo_start=date(2026, 12, 1), promo_end=date(2026, 12, 31))
    assert config.to_rule().calculate(Money("350"), on=TODAY) == Money("0.00")


def test_unknown_fee_type_is_rejected():
    with pytest.raises(ValueError):
        fixed(fee_type="flat").to_rule()


@pytest.mark.parametrize(
    "config",
    [
        fixed(fixed_amount=None),
        percentage(percentage=None),
        percentage(min_fee=None),
        tiered(tier_threshold=None),
        tiered(tier_low_fee=None),
        tiered(tier_high_fee=None),
    ],
    ids=[
        "fixed-no-amount",
        "percentage-no-rate",
        "percentage-no-min",
        "tiered-no-threshold",
        "tiered-no-low",
        "tiered-no-high",
    ],
)
def test_a_value_the_fee_type_needs_cannot_be_missing(config):
    with pytest.raises(ValueError):
        config.to_rule()


@pytest.mark.parametrize("value", ["-0.5", "100.01"])
def test_percentage_must_be_between_0_and_100(value):
    with pytest.raises(ValueError):
        percentage(percentage=Decimal(value)).to_rule()
