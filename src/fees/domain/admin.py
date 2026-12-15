"""Admin use cases: change fees, limits and promotions without redeploying (FR-24).

Every change is written to the audit log (FR-25) before it is saved. In the real
service both happen in one database transaction, so either both are kept or none.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal
from uuid import UUID

from src.fees.domain.config import FeeRuleConfig
from src.fees.domain.ports import AuditPort, FeeRuleRepository, LimitConfigRepository
from src.shared.errors import NotFoundError
from src.shared.money import Money

_LEVELS = ("basic", "verified")  # from the lowest to the highest


class FeeAdminService:
    def __init__(
        self, rules: FeeRuleRepository, limits: LimitConfigRepository, audit: AuditPort
    ) -> None:
        self._rules = rules
        self._limits = limits
        self._audit = audit

    # ------------------------------------------------------------------ limits
    async def update_limits(
        self,
        *,
        actor_id: UUID,
        verification_level: str,
        daily_limit: Money,
        min_payment: Money,
        max_payment: Money,
    ) -> None:
        current = await self._limits.get(verification_level)
        if current is None:
            raise NotFoundError(f"no limits for level {verification_level}")
        await self._validate_limits(verification_level, daily_limit, min_payment, max_payment)

        updated = replace(
            current, daily_limit=daily_limit, min_payment=min_payment, max_payment=max_payment
        )
        await self._audit.record(
            action="limit_config.updated",
            entity_type="limit_config",
            entity_id=current.id,
            actor_id=actor_id,
            reason=_describe(
                [
                    ("daily_limit", current.daily_limit, updated.daily_limit),
                    ("min_payment", current.min_payment, updated.min_payment),
                    ("max_payment", current.max_payment, updated.max_payment),
                ]
            ),
        )
        await self._limits.save(updated)

    async def _validate_limits(
        self, level: str, daily_limit: Money, min_payment: Money, max_payment: Money
    ) -> None:
        if daily_limit <= 0:
            raise ValueError("daily_limit must be positive")
        if min_payment <= 0:
            raise ValueError("min_payment must be positive")
        if max_payment < min_payment:
            raise ValueError("max_payment must not be below min_payment")
        if level not in _LEVELS:
            return
        index = _LEVELS.index(level)
        if index > 0:
            lower = await self._limits.get(_LEVELS[index - 1])
            if lower is not None and daily_limit < lower.daily_limit:
                raise ValueError("a higher level cannot have a lower daily limit")
        if index < len(_LEVELS) - 1:
            higher = await self._limits.get(_LEVELS[index + 1])
            if higher is not None and daily_limit > higher.daily_limit:
                raise ValueError("a lower level cannot have a higher daily limit")

    # ---------------------------------------------------------------- fee rule
    async def update_fee_rule(
        self,
        *,
        actor_id: UUID,
        service_id: UUID,
        fee_type: str,
        fixed_amount: Money | None = None,
        percentage: Decimal | None = None,
        min_fee: Money | None = None,
        tier_threshold: Money | None = None,
        tier_low_fee: Money | None = None,
        tier_high_fee: Money | None = None,
    ) -> None:
        current = await self._rule_for(service_id)
        updated = replace(
            current,
            fee_type=fee_type,
            fixed_amount=fixed_amount,
            percentage=percentage,
            min_fee=min_fee,
            tier_threshold=tier_threshold,
            tier_low_fee=tier_low_fee,
            tier_high_fee=tier_high_fee,
        )
        updated.to_rule()  # raises ValueError if the new values are not valid
        await self._save_rule(
            actor_id,
            "fee_rule.updated",
            updated,
            _describe(
                [
                    ("fee_type", current.fee_type, updated.fee_type),
                    ("fixed_amount", current.fixed_amount, updated.fixed_amount),
                    ("percentage", current.percentage, updated.percentage),
                    ("min_fee", current.min_fee, updated.min_fee),
                    ("tier_threshold", current.tier_threshold, updated.tier_threshold),
                    ("tier_low_fee", current.tier_low_fee, updated.tier_low_fee),
                    ("tier_high_fee", current.tier_high_fee, updated.tier_high_fee),
                ]
            ),
        )

    # -------------------------------------------------------------- promotions
    async def set_promotion(
        self, *, actor_id: UUID, service_id: UUID, start: date, end: date
    ) -> None:
        current = await self._rule_for(service_id)
        updated = replace(current, promo_start=start, promo_end=end)
        updated.to_rule()  # raises ValueError if the dates are not valid
        await self._save_rule(
            actor_id,
            "fee_rule.promotion_set",
            updated,
            f"promotion {start.isoformat()} to {end.isoformat()}",
        )

    async def clear_promotion(self, *, actor_id: UUID, service_id: UUID) -> None:
        current = await self._rule_for(service_id)
        updated = replace(current, promo_start=None, promo_end=None)
        await self._save_rule(actor_id, "fee_rule.promotion_cleared", updated, "promotion removed")

    # ----------------------------------------------------------------- helpers
    async def _rule_for(self, service_id: UUID) -> FeeRuleConfig:
        rule = await self._rules.get_by_service(service_id)
        if rule is None:
            raise NotFoundError(f"no fee rule for service {service_id}")
        return rule

    async def _save_rule(
        self, actor_id: UUID, action: str, rule: FeeRuleConfig, reason: str
    ) -> None:
        await self._audit.record(
            action=action,
            entity_type="fee_rule",
            entity_id=rule.id,
            actor_id=actor_id,
            reason=reason,
        )
        await self._rules.save(rule)


def _describe(changes: list[tuple[str, object, object]]) -> str:
    parts = [f"{name}: {old} -> {new}" for name, old, new in changes if old != new]
    return ("; ".join(parts) or "no change")[:255]
