"""Fee and limit settings as stored in the database (``fee_rules``, ``limit_configs``)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from src.fees.domain.fee_rule import FeeRule
from src.fees.domain.strategies import (
    FeeStrategy,
    FixedFeeStrategy,
    PercentageFeeStrategy,
    TieredFeeStrategy,
)
from src.shared.money import Money


@dataclass(frozen=True, slots=True)
class LimitConfig:
    """Limits of one verification level (one ``limit_configs`` row)."""

    id: UUID
    verification_level: str
    daily_limit: Money
    min_payment: Money
    max_payment: Money


@dataclass(frozen=True, slots=True)
class CommissionConfig:
    """The agent commission of one payment (one ``commissions`` row)."""

    id: UUID
    payment_id: UUID
    agent_id: UUID
    amount: Money
    rate: Decimal


@dataclass(frozen=True, slots=True)
class FeeRuleConfig:
    """The fee rule of one biller service (one ``fee_rules`` row).

    ``percentage`` is stored as a percent: 1.50 means 1.5%.
    """

    id: UUID
    service_id: UUID
    fee_type: str
    fixed_amount: Money | None = None
    percentage: Decimal | None = None
    min_fee: Money | None = None
    tier_threshold: Money | None = None
    tier_low_fee: Money | None = None
    tier_high_fee: Money | None = None
    promo_start: date | None = None
    promo_end: date | None = None

    def to_rule(self, promotion_fee: Money | None = None) -> FeeRule:
        return FeeRule(
            self._strategy(), self.promo_start, self.promo_end, promotion_fee=promotion_fee
        )

    def _strategy(self) -> FeeStrategy:
        if self.fee_type == "fixed":
            if self.fixed_amount is None:
                raise ValueError("a fixed fee needs fixed_amount")
            return FixedFeeStrategy(self.fixed_amount)
        if self.fee_type == "percentage":
            if self.percentage is None or self.min_fee is None:
                raise ValueError("a percentage fee needs percentage and min_fee")
            return PercentageFeeStrategy(self.percentage / 100, self.min_fee)
        if self.fee_type == "tiered":
            if (
                self.tier_threshold is None
                or self.tier_low_fee is None
                or self.tier_high_fee is None
            ):
                raise ValueError(
                    "a tiered fee needs tier_threshold, tier_low_fee and tier_high_fee"
                )
            return TieredFeeStrategy(self.tier_threshold, self.tier_low_fee, self.tier_high_fee)
        raise ValueError(f"unknown fee type: {self.fee_type}")
