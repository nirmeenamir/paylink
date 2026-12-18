"""SQL storage behind the fee and limit ports (see ``domain/ports.py``).

The repositories only add and change rows in the session they are given; the caller
(the API request or the payment) decides when to commit, so a payment can keep its
database changes together in one transaction (ADR-001).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.fees.domain.config import CommissionConfig, FeeRuleConfig, LimitConfig
from src.fees.models import CommissionModel, FeeRuleModel, LimitConfigModel
from src.shared.money import Money


async def _upsert(session: AsyncSession, model: type[Any], config: Any, config_id: UUID) -> None:
    """Change the row with this id, or add it when it does not exist yet."""
    row = await session.get(model, config_id)
    if row is None:
        row = model(id=config_id)
        session.add(row)
    row.apply(config)
    await session.flush()


class SqlFeeRuleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_service(self, service_id: UUID) -> FeeRuleConfig | None:
        row = await self._session.scalar(
            select(FeeRuleModel).where(FeeRuleModel.service_id == service_id)
        )
        return None if row is None else row.to_domain()

    async def save(self, config: FeeRuleConfig) -> None:
        await _upsert(self._session, FeeRuleModel, config, config.id)


class SqlLimitConfigRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, verification_level: str) -> LimitConfig | None:
        row = await self._session.scalar(
            select(LimitConfigModel).where(
                LimitConfigModel.verification_level == verification_level
            )
        )
        return None if row is None else row.to_domain()

    async def save(self, config: LimitConfig) -> None:
        await _upsert(self._session, LimitConfigModel, config, config.id)


class SqlCommissionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_payment(self, payment_id: UUID) -> CommissionConfig | None:
        row = await self._session.scalar(
            select(CommissionModel).where(CommissionModel.payment_id == payment_id)
        )
        return None if row is None else row.to_domain()

    async def save(self, config: CommissionConfig) -> None:
        await _upsert(self._session, CommissionModel, config, config.id)

    async def sum_for_payments(self, payment_ids: Sequence[UUID]) -> Money:
        if not payment_ids:
            return Money.zero()
        total = await self._session.scalar(
            select(func.coalesce(func.sum(CommissionModel.amount), 0)).where(
                CommissionModel.payment_id.in_(payment_ids)
            )
        )
        return Money(total if total is not None else 0)
