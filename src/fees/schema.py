"""Request and response models of the Fees admin API (FR-24)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from src.shared.money import Money


class LimitUpdateRequest(BaseModel):
    daily_limit: Money
    min_payment: Money
    max_payment: Money


class FeeRuleUpdateRequest(BaseModel):
    fee_type: Literal["fixed", "percentage", "tiered"]
    fixed_amount: Money | None = None
    percentage: Decimal | None = None
    min_fee: Money | None = None
    tier_threshold: Money | None = None
    tier_low_fee: Money | None = None
    tier_high_fee: Money | None = None


class PromotionRequest(BaseModel):
    start: date
    end: date


class StatusResponse(BaseModel):
    status: str = "ok"
