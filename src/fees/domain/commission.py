"""Agent commission: a share of the service fee."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID, uuid4

from src.fees.domain.config import CommissionConfig
from src.fees.domain.ports import CommissionRepository
from src.fees.domain.validation import require_non_negative, require_rate
from src.shared.money import Money


def calculate_commission(fee: Money, rate: Decimal) -> Money:
    """Return the agent's commission (fee x rate, rounded half-up to 2 decimals)."""
    require_non_negative(fee, "fee")
    require_rate(rate)
    return fee * rate


class CommissionService:
    """Records the agent's commission once per payment (FR-17, US-17).

    Calling ``record`` again for the same payment returns the first row, so a
    retry never pays the agent twice.
    """

    def __init__(self, commissions: CommissionRepository, rate: Decimal) -> None:
        require_rate(rate)
        self._commissions = commissions
        self._rate = rate

    async def record(
        self, *, payment_id: UUID, agent_id: UUID, fee: Money
    ) -> CommissionConfig:
        existing = await self._commissions.get_by_payment(payment_id)
        if existing is not None:
            return existing
        amount = calculate_commission(fee, self._rate)
        record = CommissionConfig(
            id=uuid4(),
            payment_id=payment_id,
            agent_id=agent_id,
            amount=amount,
            rate=self._rate,
        )
        await self._commissions.save(record)
        return record

    async def total_for_payments(self, payment_ids: Sequence[UUID]) -> Money:
        if not payment_ids:
            return Money.zero()
        return await self._commissions.sum_for_payments(payment_ids)
