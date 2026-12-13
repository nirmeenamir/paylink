"""Fee strategies: how much PayLink charges for one payment (brief section 2.6)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from src.core.config import FeeSettings
from src.fees.domain.strategies import (
    FeeStrategy,
    FixedFeeStrategy,
    PercentageFeeStrategy,
    TieredFeeStrategy,
)
from src.shared.money import Money

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------- fixed fee
class TestFixedFee:
    """Electricity and water: always 2.50 EGP."""

    def test_electricity_bill_costs_fixed_fee(self):
        strategy = FixedFeeStrategy(Money("2.50"))
        assert strategy.calculate(Money("350.00")) == Money("2.50")

    @pytest.mark.parametrize("amount", ["5", "350", "10000"])
    def test_fee_does_not_depend_on_amount(self, amount):
        strategy = FixedFeeStrategy(Money("2.50"))
        assert strategy.calculate(Money(amount)) == Money("2.50")

    def test_fee_is_money_not_float(self):
        result = FixedFeeStrategy(Money("2.50")).calculate(Money("100"))
        assert isinstance(result, Money)

    def test_negative_fee_is_rejected(self):
        with pytest.raises(ValueError):
            FixedFeeStrategy(Money("-1.00"))

    def test_default_config_gives_2_50(self):
        strategy = FixedFeeStrategy(FeeSettings().electricity_water.amount)
        assert strategy.calculate(Money("350")) == Money("2.50")


# ----------------------------------------------------------- percentage fee
class TestPercentageFee:
    """Mobile top-up: 1.5% of the amount, at least 1 EGP."""

    def make(self) -> PercentageFeeStrategy:
        return PercentageFeeStrategy(rate=Decimal("0.015"), min_fee=Money("1.00"))

    def test_percentage_of_amount(self):
        assert self.make().calculate(Money("100.00")) == Money("1.50")

    def test_large_amount(self):
        assert self.make().calculate(Money("1000.00")) == Money("15.00")

    def test_minimum_fee_applies_to_small_amounts(self):
        # 1.5% of 50 is 0.75, which is below the minimum of 1.00
        assert self.make().calculate(Money("50.00")) == Money("1.00")

    def test_minimum_fee_applies_just_below_threshold(self):
        # 1.5% of 66.67 is 1.00005 -> rounds to 1.00 (and the minimum is 1.00)
        assert self.make().calculate(Money("66.67")) == Money("1.00")

    def test_result_is_rounded_half_up_to_two_decimals(self):
        # 1.5% of 500.50 = 7.5075 -> 7.51
        assert self.make().calculate(Money("500.50")) == Money("7.51")

    def test_default_config_gives_1_5_percent_min_1(self):
        settings = FeeSettings().mobile_topup
        strategy = PercentageFeeStrategy(settings.percentage, settings.min_fee)
        assert strategy.calculate(Money("200")) == Money("3.00")
        assert strategy.calculate(Money("10")) == Money("1.00")

    @pytest.mark.parametrize("rate", ["-0.01", "1.01"])
    def test_rate_must_be_between_0_and_1(self, rate):
        with pytest.raises(ValueError):
            PercentageFeeStrategy(rate=Decimal(rate), min_fee=Money("1.00"))

    def test_negative_minimum_is_rejected(self):
        with pytest.raises(ValueError):
            PercentageFeeStrategy(rate=Decimal("0.015"), min_fee=Money("-1.00"))


# --------------------------------------------------------------- tiered fee
class TestTieredFee:
    """Internet: 2 EGP up to 200 EGP, 4 EGP above."""

    def make(self) -> TieredFeeStrategy:
        return TieredFeeStrategy(
            threshold=Money("200.00"), low_fee=Money("2.00"), high_fee=Money("4.00")
        )

    @pytest.mark.parametrize("amount", ["5", "100", "199.99"])
    def test_below_threshold_pays_low_fee(self, amount):
        assert self.make().calculate(Money(amount)) == Money("2.00")

    def test_exactly_at_threshold_pays_low_fee(self):
        # "up to 200" includes 200
        assert self.make().calculate(Money("200.00")) == Money("2.00")

    @pytest.mark.parametrize("amount", ["200.01", "500", "10000"])
    def test_above_threshold_pays_high_fee(self, amount):
        assert self.make().calculate(Money(amount)) == Money("4.00")

    def test_default_config_gives_2_and_4(self):
        s = FeeSettings().internet
        strategy = TieredFeeStrategy(s.threshold, s.low_fee, s.high_fee)
        assert strategy.calculate(Money("150")) == Money("2.00")
        assert strategy.calculate(Money("250")) == Money("4.00")

    def test_high_fee_cannot_be_below_low_fee(self):
        with pytest.raises(ValueError):
            TieredFeeStrategy(Money("200"), low_fee=Money("4"), high_fee=Money("2"))


# -------------------------------------------------------- shared behaviour
@pytest.mark.parametrize(
    "strategy",
    [
        FixedFeeStrategy(Money("2.50")),
        PercentageFeeStrategy(Decimal("0.015"), Money("1.00")),
        TieredFeeStrategy(Money("200"), Money("2"), Money("4")),
    ],
    ids=["fixed", "percentage", "tiered"],
)
class TestAllStrategies:
    def test_is_a_fee_strategy(self, strategy):
        assert isinstance(strategy, FeeStrategy)

    @pytest.mark.parametrize("amount", ["0", "-5"])
    def test_non_positive_amount_is_rejected(self, strategy, amount):
        with pytest.raises(ValueError):
            strategy.calculate(Money(amount))
