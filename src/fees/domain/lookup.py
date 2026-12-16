"""Shared lookups: find a stored setting or raise NotFoundError."""

from __future__ import annotations

from uuid import UUID

from src.fees.domain.config import FeeRuleConfig, LimitConfig
from src.fees.domain.ports import FeeRuleRepository, LimitConfigRepository
from src.shared.errors import NotFoundError


async def require_fee_rule(rules: FeeRuleRepository, service_id: UUID) -> FeeRuleConfig:
    config = await rules.get_by_service(service_id)
    if config is None:
        raise NotFoundError(f"no fee rule for service {service_id}")
    return config


async def require_limits(limits: LimitConfigRepository, verification_level: str) -> LimitConfig:
    config = await limits.get(verification_level.lower())
    if config is None:
        raise NotFoundError(f"no limits for level {verification_level}")
    return config
