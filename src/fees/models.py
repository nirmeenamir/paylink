"""Tables owned by the Fees module (ADR-003): fee_rules, limit_configs and commissions."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import CheckConstraint, Date, Enum, ForeignKey, Numeric, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base
from src.fees.domain.config import CommissionConfig, FeeRuleConfig, LimitConfig
from src.shared.money import Money, MoneyType


class FeeType(StrEnum):
    FIXED = "fixed"
    PERCENTAGE = "percentage"
    TIERED = "tiered"


class FeeRuleModel(Base):
    """One fee rule per biller service. ``percentage`` is a percent: 1.50 means 1.5%."""

    __tablename__ = "fee_rules"
    __table_args__ = (
        CheckConstraint("percentage >= 0 AND percentage <= 100", name="percentage_range"),
        CheckConstraint(
            "(promo_start IS NULL AND promo_end IS NULL)"
            " OR (promo_start IS NOT NULL AND promo_end IS NOT NULL AND promo_end >= promo_start)",
            name="promo_dates",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("biller_services.id"), unique=True)
    fee_type: Mapped[FeeType] = mapped_column(
        Enum(FeeType, name="fee_type", values_callable=lambda e: [m.value for m in e])
    )
    fixed_amount: Mapped[Money | None] = mapped_column(MoneyType())
    percentage: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    min_fee: Mapped[Money | None] = mapped_column(MoneyType())
    tier_threshold: Mapped[Money | None] = mapped_column(MoneyType())
    tier_low_fee: Mapped[Money | None] = mapped_column(MoneyType())
    tier_high_fee: Mapped[Money | None] = mapped_column(MoneyType())
    promo_start: Mapped[date | None] = mapped_column(Date)
    promo_end: Mapped[date | None] = mapped_column(Date)

    def to_domain(self) -> FeeRuleConfig:
        return FeeRuleConfig(
            id=self.id,
            service_id=self.service_id,
            fee_type=FeeType(self.fee_type).value,
            fixed_amount=self.fixed_amount,
            percentage=self.percentage,
            min_fee=self.min_fee,
            tier_threshold=self.tier_threshold,
            tier_low_fee=self.tier_low_fee,
            tier_high_fee=self.tier_high_fee,
            promo_start=self.promo_start,
            promo_end=self.promo_end,
        )

    def apply(self, config: FeeRuleConfig) -> None:
        """Copy the values of a domain object into this row."""
        self.service_id = config.service_id
        self.fee_type = FeeType(config.fee_type)
        self.fixed_amount = config.fixed_amount
        self.percentage = config.percentage
        self.min_fee = config.min_fee
        self.tier_threshold = config.tier_threshold
        self.tier_low_fee = config.tier_low_fee
        self.tier_high_fee = config.tier_high_fee
        self.promo_start = config.promo_start
        self.promo_end = config.promo_end


class LimitConfigModel(Base):
    """Payment limits of one verification level (``basic`` or ``verified``)."""

    __tablename__ = "limit_configs"
    __table_args__ = (
        CheckConstraint("verification_level IN ('basic', 'verified')", name="level_known"),
        CheckConstraint("daily_limit > 0", name="daily_limit_positive"),
        CheckConstraint("min_payment > 0", name="min_payment_positive"),
        CheckConstraint("max_payment >= min_payment", name="payment_range"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    verification_level: Mapped[str] = mapped_column(String(16), unique=True)
    daily_limit: Mapped[Money] = mapped_column(MoneyType())
    min_payment: Mapped[Money] = mapped_column(MoneyType())
    max_payment: Mapped[Money] = mapped_column(MoneyType())

    def to_domain(self) -> LimitConfig:
        return LimitConfig(
            id=self.id,
            verification_level=self.verification_level,
            daily_limit=self.daily_limit,
            min_payment=self.min_payment,
            max_payment=self.max_payment,
        )

    def apply(self, config: LimitConfig) -> None:
        self.verification_level = config.verification_level
        self.daily_limit = config.daily_limit
        self.min_payment = config.min_payment
        self.max_payment = config.max_payment


class CommissionModel(Base):
    """The agent commission of one payment (``payments`` is 1 -> 0..1 ``commissions``)."""

    __tablename__ = "commissions"
    __table_args__ = (
        CheckConstraint("amount >= 0", name="amount_non_negative"),
        CheckConstraint("rate >= 0 AND rate <= 1", name="rate_range"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    payment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payments.id"), unique=True, nullable=False
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    amount: Mapped[Money] = mapped_column(MoneyType(), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)

    def to_domain(self) -> CommissionConfig:
        return CommissionConfig(
            id=self.id,
            payment_id=self.payment_id,
            agent_id=self.agent_id,
            amount=self.amount,
            rate=self.rate,
        )

    def apply(self, config: CommissionConfig) -> None:
        self.payment_id = config.payment_id
        self.agent_id = config.agent_id
        self.amount = config.amount
        self.rate = config.rate
