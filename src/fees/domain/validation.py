"""Small shared checks for the fees domain."""

from __future__ import annotations

from decimal import Decimal

from src.shared.money import Money


def require_non_negative(value: Money, name: str) -> None:
    if value < 0:
        raise ValueError(f"{name} must not be negative")


def require_rate(rate: Decimal, name: str = "rate") -> None:
    if rate < 0 or rate > 1:
        raise ValueError(f"{name} must be between 0 and 1")
