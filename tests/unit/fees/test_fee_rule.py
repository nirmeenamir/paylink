"""FeeRule: one biller service's strategy plus its optional promotion dates."""

from __future__ import annotations

from datetime import date

import pytest

from src.fees.domain.fee_rule import FeeRule
from src.fees.domain.strategies import FixedFeeStrategy
from src.shared.money import Money

pytestmark = pytest.mark.unit

TODAY = date(2026, 12, 13)


def rule(promo_start: date | None = None, promo_end: date | None = None) -> FeeRule:
    return FeeRule(
        strategy=FixedFeeStrategy(Money("2.50")),
        promo_start=promo_start,
        promo_end=promo_end,
    )


def test_without_promotion_the_normal_fee_applies():
    assert rule().calculate(Money("350"), on=TODAY) == Money("2.50")


def test_during_promotion_the_fee_is_zero():
    promo = rule(date(2026, 12, 1), date(2026, 12, 31))
    assert promo.calculate(Money("350"), on=TODAY) == Money("0.00")


def test_promotion_start_day_is_included():
    promo = rule(TODAY, date(2026, 12, 31))
    assert promo.calculate(Money("350"), on=TODAY) == Money("0.00")


def test_promotion_end_day_is_included():
    promo = rule(date(2026, 12, 1), TODAY)
    assert promo.calculate(Money("350"), on=TODAY) == Money("0.00")


def test_day_before_promotion_pays_normal_fee():
    promo = rule(date(2026, 12, 14), date(2026, 12, 31))
    assert promo.calculate(Money("350"), on=TODAY) == Money("2.50")


def test_day_after_promotion_pays_normal_fee():
    promo = rule(date(2026, 12, 1), date(2026, 12, 12))
    assert promo.calculate(Money("350"), on=TODAY) == Money("2.50")


def test_is_promotion_active():
    promo = rule(date(2026, 12, 1), date(2026, 12, 31))
    assert promo.is_promotion_active(TODAY) is True
    assert promo.is_promotion_active(date(2027, 1, 1)) is False
    assert rule().is_promotion_active(TODAY) is False


def test_promotion_needs_both_dates_or_none():
    with pytest.raises(ValueError):
        rule(promo_start=date(2026, 12, 1), promo_end=None)
    with pytest.raises(ValueError):
        rule(promo_start=None, promo_end=date(2026, 12, 31))


def test_promotion_end_cannot_be_before_start():
    with pytest.raises(ValueError):
        rule(date(2026, 12, 31), date(2026, 12, 1))
