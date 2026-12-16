"""Fees admin API (FR-24): edit fees, limits and promotions without redeploying.

Every change is written to the audit log (FR-25) by ``FeeAdminService`` in the
same transaction as the change itself, so the route commits after the service
succeeds and leaves nothing saved when it raises.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Depends

from src.fees.domain.admin import FeeAdminService
from src.fees.repository import SqlFeeRuleRepository, SqlLimitConfigRepository
from src.identity.dependency import CurrentAdmin, SessionDB
from src.shared.audit import AuditLogService
from src.shared.errors import UnprocessableEntityError

from .schema import (
    FeeRuleUpdateRequest,
    LimitUpdateRequest,
    PromotionRequest,
    StatusResponse,
)

fees_router = APIRouter(prefix="/admin/fees", tags=["fees-admin"])


async def get_fee_admin_service(db: SessionDB) -> AsyncIterator[FeeAdminService]:
    """The admin service wired to the database session of this request."""
    yield FeeAdminService(
        rules=SqlFeeRuleRepository(db),
        limits=SqlLimitConfigRepository(db),
        audit=AuditLogService(db),
    )


AdminService = Depends(get_fee_admin_service)


@fees_router.patch("/limits/{verification_level}", response_model=StatusResponse)
async def update_limits(
    verification_level: str,
    data: LimitUpdateRequest,
    admin_id: CurrentAdmin,
    db: SessionDB,
    service: FeeAdminService = AdminService,
) -> StatusResponse:
    try:
        await service.update_limits(
            actor_id=admin_id,
            verification_level=verification_level,
            daily_limit=data.daily_limit,
            min_payment=data.min_payment,
            max_payment=data.max_payment,
        )
    except ValueError as exc:
        raise UnprocessableEntityError(str(exc)) from exc
    await db.commit()
    return StatusResponse()


@fees_router.patch("/services/{service_id}/rule", response_model=StatusResponse)
async def update_fee_rule(
    service_id: UUID,
    data: FeeRuleUpdateRequest,
    admin_id: CurrentAdmin,
    db: SessionDB,
    service: FeeAdminService = AdminService,
) -> StatusResponse:
    try:
        await service.update_fee_rule(
            actor_id=admin_id,
            service_id=service_id,
            fee_type=data.fee_type,
            fixed_amount=data.fixed_amount,
            percentage=data.percentage,
            min_fee=data.min_fee,
            tier_threshold=data.tier_threshold,
            tier_low_fee=data.tier_low_fee,
            tier_high_fee=data.tier_high_fee,
        )
    except ValueError as exc:
        raise UnprocessableEntityError(str(exc)) from exc
    await db.commit()
    return StatusResponse()


@fees_router.put("/services/{service_id}/promotion", response_model=StatusResponse)
async def set_promotion(
    service_id: UUID,
    data: PromotionRequest,
    admin_id: CurrentAdmin,
    db: SessionDB,
    service: FeeAdminService = AdminService,
) -> StatusResponse:
    try:
        await service.set_promotion(
            actor_id=admin_id,
            service_id=service_id,
            start=data.start,
            end=data.end,
        )
    except ValueError as exc:
        raise UnprocessableEntityError(str(exc)) from exc
    await db.commit()
    return StatusResponse()


@fees_router.delete("/services/{service_id}/promotion", response_model=StatusResponse)
async def clear_promotion(
    service_id: UUID,
    admin_id: CurrentAdmin,
    db: SessionDB,
    service: FeeAdminService = AdminService,
) -> StatusResponse:
    await service.clear_promotion(actor_id=admin_id, service_id=service_id)
    await db.commit()
    return StatusResponse()


__all__ = ["fees_router", "get_fee_admin_service"]
