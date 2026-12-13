"""Fee strategies (Strategy pattern): one class per way of calculating a fee."""

from __future__ import annotations

from abc import ABC, abstractmethod
from decimal import Decimal

from src.shared.money import Money


class FeeStrategy(ABC):
    """Calculates the service fee PayLink charges for one payment amount."""

    @abstractmethod
    def calculate(self, amount: Money) -> Money: ...


class FixedFeeStrategy(FeeStrategy):
    """Same fee for every amount (electricity and water: 2.50 EGP)."""

    def __init__(self, fee: Money) -> None:
        if fee < 0:
            raise ValueError("fee must not be negative")
        self.fee = fee

    def calculate(self, amount: Money) -> Money:
        if amount <= 0:
            raise ValueError("amount must be positive")
        return self.fee


class PercentageFeeStrategy(FeeStrategy):
    """A percentage of the amount with a minimum (mobile top-up: 1.5%, min 1 EGP)."""

    def __init__(self, rate: Decimal, min_fee: Money) -> None:
        if rate < 0 or rate > 1:
            raise ValueError("rate must be between 0 and 1")
        if min_fee < 0:
            raise ValueError("min_fee must not be negative")
        self.rate = rate
        self.min_fee = min_fee

    def calculate(self, amount: Money) -> Money:
        if amount <= 0:
            raise ValueError("amount must be positive")
        fee = amount * self.rate
        return fee if fee >= self.min_fee else self.min_fee


class TieredFeeStrategy(FeeStrategy):
    """Low fee up to a threshold (included), high fee above it (internet: 2 / 4 EGP)."""

    def __init__(self, threshold: Money, low_fee: Money, high_fee: Money) -> None:
        if low_fee < 0 or high_fee < 0:
            raise ValueError("fees must not be negative")
        if high_fee < low_fee:
            raise ValueError("high_fee must not be below low_fee")
        self.threshold = threshold
        self.low_fee = low_fee
        self.high_fee = high_fee

    def calculate(self, amount: Money) -> Money:
        if amount <= 0:
            raise ValueError("amount must be positive")
        return self.low_fee if amount <= self.threshold else self.high_fee
