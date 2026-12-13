"""Daily limit rule: total paid today plus this payment must stay within the limit."""

from __future__ import annotations

from src.fraud.domain.codes import FraudCode
from src.fraud.domain.models import FraudRequest, FraudResult
from src.fraud.domain.ports import Clock, LimitsProvider, PaymentHistory
from src.fraud.domain.rule import FraudRule


class DailyLimitRule(FraudRule):
    def __init__(self, history: PaymentHistory, limits: LimitsProvider, clock: Clock) -> None:
        super().__init__()
        self._history = history
        self._limits = limits
        self._clock = clock

    async def evaluate(self, request: FraudRequest) -> FraudResult:
        limit = await self._limits.daily_limit_for(request.verification_level)
        today = self._clock.now().date()
        already_paid = await self._history.total_paid_on(request.user_id, today)
        if already_paid + request.amount > limit:
            return FraudResult.rejected(
                FraudCode.DAILY_LIMIT_EXCEEDED,
                f"Daily limit of {limit} EGP would be exceeded",
            )
        return FraudResult.ok()
