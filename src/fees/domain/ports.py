"""What the fees admin needs: storage for the settings and the audit log."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from src.fees.domain.config import CommissionConfig, FeeRuleConfig, LimitConfig
from src.shared.money import Money


class FeeRuleRepository(Protocol):
    async def get_by_service(self, service_id: UUID) -> FeeRuleConfig | None: ...

    async def save(self, config: FeeRuleConfig) -> None: ...


class LimitConfigRepository(Protocol):
    async def get(self, verification_level: str) -> LimitConfig | None: ...

    async def save(self, config: LimitConfig) -> None: ...


class CommissionRepository(Protocol):
    async def get_by_payment(self, payment_id: UUID) -> CommissionConfig | None: ...

    async def save(self, config: CommissionConfig) -> None: ...

    async def sum_for_payments(self, payment_ids: Sequence[UUID]) -> Money: ...


class AuditPort(Protocol):
    async def record(
        self,
        *,
        action: str,
        entity_type: str,
        entity_id: UUID | None = None,
        actor_id: UUID | None = None,
        reason: str | None = None,
    ) -> object: ...
