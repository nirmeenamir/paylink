"""Velocity rule: too many payments in a short time blocks the account for a while."""

from __future__ import annotations

from datetime import timedelta

from src.fraud.domain.codes import FraudCode
from src.fraud.domain.models import FraudRequest, FraudResult
from src.fraud.domain.ports import AccountDirectory, Clock, PaymentHistory
from src.fraud.domain.rule import FraudRule


class VelocityRule(FraudRule):
    def __init__(
        self,
        history: PaymentHistory,
        accounts: AccountDirectory,
        clock: Clock,
        max_payments: int,
        window_seconds: int,
        block_minutes: int,
    ) -> None:
        super().__init__()
        self._history = history
        self._accounts = accounts
        self._clock = clock
        self._max_payments = max_payments
        self._window = timedelta(seconds=window_seconds)
        self._block = timedelta(minutes=block_minutes)

    async def evaluate(self, request: FraudRequest) -> FraudResult:
        now = self._clock.now()
        recent = await self._history.count_since(request.user_id, now - self._window)
        if recent >= self._max_payments:
            await self._accounts.block_temporarily(
                request.user_id, now + self._block, "velocity rule"
            )
            return FraudResult.rejected(
                FraudCode.VELOCITY_EXCEEDED,
                "Too many payments in a short time. The account is blocked for a while",
            )
        return FraudResult.ok()
