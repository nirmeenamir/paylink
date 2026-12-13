"""Agent commission: a share of the service fee."""

from __future__ import annotations

from decimal import Decimal

from src.shared.money import Money


def calculate_commission(fee: Money, rate: Decimal) -> Money:
    """Return the agent's commission (fee x rate, rounded half-up to 2 decimals)."""
    if fee < 0:
        raise ValueError("fee must not be negative")
    if rate < 0 or rate > 1:
        raise ValueError("rate must be between 0 and 1")
    return fee * rate
