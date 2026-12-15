"""FeeService: the public interface of the Fees module (ADR-003).

Payment asks it for fees and quotes, Fraud reads the daily limit through it, and
the admin changes the stored settings (see ``admin.py``), which this service reads
again on every call, so a change works at once without redeploying.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from src.fees.domain.commission import calculate_commission
from src.fees.domain.config import LimitConfig
from src.fees.domain.ports import FeeRuleRepository, LimitConfigRepository
from src.fees.domain.validation import require_rate
from src.shared.errors import NotFoundError
from src.shared.money import Money


@dataclass(frozen=True, slots=True)
class FeeQuote:
    """What the customer sees before paying: the bill, the fee and the total."""

    amount: Money
    fee: Money
    total: Money


class FeeService:
    def __init__(
        self,
        rules: FeeRuleRepository,
        limits: LimitConfigRepository,
        commission_rate: Decimal,
    ) -> None:
        require_rate(commission_rate, "commission_rate")
        self._rules = rules
        self._limits = limits
        self._commission_rate = commission_rate

    async def calculate_fee(self, service_id: UUID, amount: Money, on_date: date) -> Money:
        config = await self._rules.get_by_service(service_id)
        if config is None:
            raise NotFoundError(f"no fee rule for service {service_id}")
        return config.to_rule().calculate(amount, on=on_date)

    async def quote(self, service_id: UUID, amount: Money, on_date: date) -> FeeQuote:
        fee = await self.calculate_fee(service_id, amount, on_date)
        return FeeQuote(amount=amount, fee=fee, total=amount + fee)

    def calculate_commission(self, fee: Money) -> Money:
        return calculate_commission(fee, self._commission_rate)

    async def limits_for(self, verification_level: str) -> LimitConfig:
        config = await self._limits.get(verification_level)
        if config is None:
            raise NotFoundError(f"no limits for level {verification_level}")
        return config

    async def daily_limit_for(self, verification_level: str) -> Money:
        return (await self.limits_for(verification_level)).daily_limit
