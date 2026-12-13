"""What the fraud rules need from other modules (ADR-003: ask their public interfaces).

Fraud owns no tables. Payment history comes from Payment Processing, blocked status
from Accounts, and limits from Fees.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Protocol

from src.shared.money import Money


class Clock(Protocol):
    def now(self) -> datetime: ...


class PaymentHistory(Protocol):
    async def total_paid_on(self, user_id: str, day: date) -> Money: ...

    async def count_since(self, user_id: str, since: datetime) -> int: ...


class AccountDirectory(Protocol):
    async def is_blocked(self, user_id: str, at: datetime) -> bool: ...

    async def block_temporarily(self, user_id: str, until: datetime, reason: str) -> None: ...


class LimitsProvider(Protocol):
    async def daily_limit_for(self, verification_level: str) -> Money: ...
