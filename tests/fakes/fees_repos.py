"""In-memory repositories for the fee and limit settings.

The real ones will read and write the ``fee_rules`` and ``limit_configs`` tables.
Until those exist, the admin tests use these fakes.
"""

from __future__ import annotations

from uuid import UUID

from src.fees.domain.config import FeeRuleConfig, LimitConfig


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
