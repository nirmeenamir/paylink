"""In-memory stand-ins for what the fraud rules need from other modules.

The real data comes from Payment Processing (history), Accounts (blocked status)
and Fees (limits). Until those exist, fraud tests use these fakes with ``FakeClock``.
"""

from __future__ import annotations

from datetime import date, datetime

from src.core.config import LimitSettings
from src.shared.money import Money
from tests.fakes.clock import FakeClock


class FakePaymentHistory:
    """Remembers payments with the time they were made (read from the clock)."""

    def __init__(self, clock: FakeClock) -> None:
        self._clock = clock
        self._payments: list[tuple[str, Money, datetime]] = []

    def record(self, user_id: str, amount: Money) -> None:
        self._payments.append((user_id, amount, self._clock.now()))

    async def total_paid_on(self, user_id: str, day: date) -> Money:
        total = Money.zero()
        for owner, amount, when in self._payments:
            if owner == user_id and when.date() == day:
                total += amount
        return total

    async def count_since(self, user_id: str, since: datetime) -> int:
        return sum(1 for owner, _, when in self._payments if owner == user_id and when >= since)


class FakeAccountDirectory:
    """Blocked status: permanent blocks (support) and temporary blocks (velocity)."""

    def __init__(self) -> None:
        self._permanent: set[str] = set()
        self._blocked_until: dict[str, datetime] = {}

    def block_permanently(self, user_id: str) -> None:
        self._permanent.add(user_id)

    def blocked_until(self, user_id: str) -> datetime | None:
        return self._blocked_until.get(user_id)

    async def is_blocked(self, user_id: str, at: datetime) -> bool:
        if user_id in self._permanent:
            return True
        until = self._blocked_until.get(user_id)
        return until is not None and at < until

    async def block_temporarily(self, user_id: str, until: datetime, reason: str) -> None:
        self._blocked_until[user_id] = until


class FakeLimits:
    """Daily limits per verification level (defaults come from the brief via config)."""

    def __init__(self) -> None:
        settings = LimitSettings()
        self._daily = {
            "basic": settings.basic_daily_limit,
            "verified": settings.verified_daily_limit,
        }

    async def daily_limit_for(self, verification_level: str) -> Money:
        return self._daily[verification_level]
