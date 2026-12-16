"""SQL storage behind the fee and limit ports (see ``domain/ports.py``).

The repositories only add and change rows in the session they are given; the caller
(the API request or the payment) decides when to commit, so a payment can keep its
database changes together in one transaction (ADR-001).
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.fees.domain.config import FeeRuleConfig, LimitConfig
from src.fees.models import FeeRuleModel, LimitConfigModel


class SqlFeeRuleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_service(self, service_id: UUID) -> FeeRuleConfig | None:
        row = await self._session.scalar(
            select(FeeRuleModel).where(FeeRuleModel.service_id == service_id)
        )
        return None if row is None else row.to_domain()

    async def save(self, config: FeeRuleConfig) -> None:
        row = await self._session.get(FeeRuleModel, config.id)
        if row is None:
            row = FeeRuleModel(id=config.id)
            self._session.add(row)
        row.apply(config)
        await self._session.flush()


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
        row = await self._session.get(LimitConfigModel, config.id)
        if row is None:
            row = LimitConfigModel(id=config.id)
            self._session.add(row)
        row.apply(config)
        await self._session.flush()
