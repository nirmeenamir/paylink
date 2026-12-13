"""Fee strategies (Strategy pattern): one class per way of calculating a fee."""

from __future__ import annotations

from abc import ABC, abstractmethod
from decimal import Decimal

from src.fees.domain.validation import require_non_negative, require_rate
from src.shared.money import Money


class FeeStrategy(ABC):
    """Calculates the service fee PayLink charges for one payment amount.

    ``calculate`` checks the amount once; subclasses only implement ``_fee_for``.
    """

    def calculate(self, amount: Money) -> Money:
        if amount <= 0:
            raise ValueError("amount must be positive")
        return self._fee_for(amount)

    @abstractmethod
    def _fee_for(self, amount: Money) -> Money: ...


class FixedFeeStrategy(FeeStrategy):
    """Same fee for every amount (electricity and water: 2.50 EGP)."""

    def __init__(self, fee: Money) -> None:
        require_non_negative(fee, "fee")
        self.fee = fee

    def _fee_for(self, amount: Money) -> Money:
        return self.fee


class PercentageFeeStrategy(FeeStrategy):
    """A percentage of the amount with a minimum (mobile top-up: 1.5%, min 1 EGP)."""

    def __init__(self, rate: Decimal, min_fee: Money) -> None:
        require_rate(rate)
        require_non_negative(min_fee, "min_fee")
        self.rate = rate
        self.min_fee = min_fee

    def _fee_for(self, amount: Money) -> Money:
        return max(amount * self.rate, self.min_fee)


class TieredFeeStrategy(FeeStrategy):
    """Low fee up to a threshold (included), high fee above it (internet: 2 / 4 EGP)."""

    def __init__(self, threshold: Money, low_fee: Money, high_fee: Money) -> None:
        require_non_negative(low_fee, "low_fee")
        require_non_negative(high_fee, "high_fee")
        if high_fee < low_fee:
            raise ValueError("high_fee must not be below low_fee")
        self.threshold = threshold
        self.low_fee = low_fee
        self.high_fee = high_fee

    def _fee_for(self, amount: Money) -> Money:
        return self.low_fee if amount <= self.threshold else self.high_fee
