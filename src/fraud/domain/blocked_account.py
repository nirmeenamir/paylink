"""Blocked-account rule: a blocked account cannot pay."""

from __future__ import annotations

from src.fraud.domain.codes import FraudCode
from src.fraud.domain.models import FraudRequest, FraudResult
from src.fraud.domain.ports import AccountDirectory, Clock
from src.fraud.domain.rule import FraudRule


class BlockedAccountRule(FraudRule):
    def __init__(self, accounts: AccountDirectory, clock: Clock) -> None:
        super().__init__()
        self._accounts = accounts
        self._clock = clock

    async def evaluate(self, request: FraudRequest) -> FraudResult:
        if await self._accounts.is_blocked(request.user_id, self._clock.now()):
            return FraudResult.rejected(FraudCode.ACCOUNT_BLOCKED, "This account is blocked")
        return FraudResult.ok()
