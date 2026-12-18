"""In-memory repositories for the fee and limit settings.

The real ones will read and write the ``fee_rules`` and ``limit_configs`` tables.
Until those exist, the admin tests use these fakes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from src.fees.domain.config import FeeRuleConfig, LimitConfig
from src.shared.money import Money

if TYPE_CHECKING:
    from src.fees.domain.config import CommissionConfig


class InMemoryFeeRuleRepository:
    def __init__(self, configs: list[FeeRuleConfig] | None = None) -> None:
        self._by_service: dict[UUID, FeeRuleConfig] = {c.service_id: c for c in configs or []}

    async def get_by_service(self, service_id: UUID) -> FeeRuleConfig | None:
        return self._by_service.get(service_id)

    async def save(self, config: FeeRuleConfig) -> None:
        self._by_service[config.service_id] = config


class InMemoryLimitConfigRepository:
    def __init__(self, configs: list[LimitConfig] | None = None) -> None:
        self._by_level: dict[str, LimitConfig] = {c.verification_level: c for c in configs or []}

    async def get(self, verification_level: str) -> LimitConfig | None:
        return self._by_level.get(verification_level)

    async def save(self, config: LimitConfig) -> None:
        self._by_level[config.verification_level] = config


class InMemoryCommissionRepository:
    def __init__(self, configs: list[CommissionConfig] | None = None) -> None:
        self.saved: list[CommissionConfig] = []
        self.sum_calls: list[list[UUID]] = []
        self._by_payment: dict[UUID, CommissionConfig] = {
            c.payment_id: c for c in configs or []
        }

    async def get_by_payment(self, payment_id: UUID) -> CommissionConfig | None:
        return self._by_payment.get(payment_id)

    async def save(self, config: CommissionConfig) -> None:
        self.saved.append(config)
        self._by_payment[config.payment_id] = config

    async def sum_for_payments(self, payment_ids: list[UUID]):
        self.sum_calls.append(list(payment_ids))
        total = Money.zero()
        for payment_id in payment_ids:
            record = self._by_payment.get(payment_id)
            if record is not None:
                total = total + record.amount
        return total
