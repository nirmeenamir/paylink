"""Agent commission: 40% of the service fee (brief section 2.6)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from src.core.config import CommissionSettings
from src.fees.domain.commission import calculate_commission
from src.shared.money import Money

pytestmark = pytest.mark.unit

RATE = Decimal("0.40")


def test_commission_is_40_percent_of_electricity_fee():
    assert calculate_commission(Money("2.50"), RATE) == Money("1.00")


def test_commission_on_a_percentage_fee():
    assert calculate_commission(Money("1.50"), RATE) == Money("0.60")


def test_no_fee_means_no_commission():
    # e.g. during a promotion the fee is 0, so the agent earns 0
    assert calculate_commission(Money("0.00"), RATE) == Money("0.00")


def test_commission_is_rounded_half_up_to_two_decimals():
    # 0.01 * 0.50 = 0.005 -> 0.01
    assert calculate_commission(Money("0.01"), Decimal("0.50")) == Money("0.01")


def test_commission_is_money():
    assert isinstance(calculate_commission(Money("2.50"), RATE), Money)


def test_default_config_rate_is_40_percent():
    rate = CommissionSettings().rate
    assert calculate_commission(Money("4.00"), rate) == Money("1.60")


def test_negative_fee_is_rejected():
    with pytest.raises(ValueError):
        calculate_commission(Money("-1.00"), RATE)


@pytest.mark.parametrize("rate", ["-0.1", "1.1"])
def test_rate_must_be_between_0_and_1(rate):
    with pytest.raises(ValueError):
        calculate_commission(Money("2.50"), Decimal(rate))
