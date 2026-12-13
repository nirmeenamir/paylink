"""Machine-readable reasons a payment can be rejected by the fraud checks."""

from __future__ import annotations

from enum import StrEnum


class FraudCode(StrEnum):
    DAILY_LIMIT_EXCEEDED = "DAILY_LIMIT_EXCEEDED"
    VELOCITY_EXCEEDED = "VELOCITY_EXCEEDED"
    ACCOUNT_BLOCKED = "ACCOUNT_BLOCKED"
