"""build_fee_service: the Fees public service wired to the database and configuration.

The commission rate comes from the business configuration (``config/business.yaml``),
not from code (brief section 2.6, NFR-7).
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import get_business_config
from src.fees.domain.commission import CommissionService
from src.fees.domain.service import FeeService
from src.fees.repository import (
    SqlCommissionRepository,
    SqlFeeRuleRepository,
    SqlLimitConfigRepository,
)


def build_fee_service(db: AsyncSession) -> FeeService:
    """A FeeService that reads the stored rules and limits on every call."""
    config = get_business_config()
    return FeeService(
        rules=SqlFeeRuleRepository(db),
        limits=SqlLimitConfigRepository(db),
        commission_rate=config.commission.rate,
        promotion_fee=config.fees.promotion_fee,
    )


def build_commission_service(db: AsyncSession) -> CommissionService:
    """A CommissionService that reads records for this database session."""
    config = get_business_config()
    return CommissionService(
        commissions=SqlCommissionRepository(db),
        rate=config.commission.rate,
    )


__all__ = ["build_commission_service", "build_fee_service"]
