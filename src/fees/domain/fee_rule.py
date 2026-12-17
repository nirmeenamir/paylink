"""FeeRule: a fee strategy plus an optional promotion period."""

from __future__ import annotations

from datetime import date

from src.fees.domain.strategies import FeeStrategy
from src.fees.domain.validation import zero_or
from src.shared.money import Money


class FeeRule:
    """The fee rule of one biller service.

    During the promotion period (both dates included) the fee is the configured
    promotion fee (zero by default).
    """

    def __init__(
        self,
        strategy: FeeStrategy,
        promo_start: date | None = None,
        promo_end: date | None = None,
        promotion_fee: Money | None = None,
    ) -> None:
        if (promo_start is None) != (promo_end is None):
            raise ValueError("promotion needs both start and end dates, or neither")
        if promo_start is not None and promo_end is not None and promo_end < promo_start:
            raise ValueError("promotion end cannot be before its start")
        self.strategy = strategy
        self.promo_start = promo_start
        self.promo_end = promo_end
        self.promotion_fee = zero_or(promotion_fee)

    def is_promotion_active(self, on: date) -> bool:
        if self.promo_start is None or self.promo_end is None:
            return False
        return self.promo_start <= on <= self.promo_end

    def calculate(self, amount: Money, on: date) -> Money:
        if self.is_promotion_active(on):
            return self.promotion_fee
        return self.strategy.calculate(amount)
