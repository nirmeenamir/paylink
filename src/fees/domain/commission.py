"""Agent commission: a share of the service fee."""

from __future__ import annotations

from decimal import Decimal

from src.fees.domain.validation import require_non_negative, require_rate
from src.shared.money import Money


def calculate_commission(fee: Money, rate: Decimal) -> Money:
    """Return the agent's commission (fee x rate, rounded half-up to 2 decimals)."""
    require_non_negative(fee, "fee")
    require_rate(rate)
    return fee * rate
