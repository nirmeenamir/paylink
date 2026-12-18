"""Seed the default fee rules for the services created by the Biller Catalog seed.

Run after the catalog seed:
    python -m src.biller_catalog.seed
    python -m src.fees.seed
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.biller_catalog.service import list_services
from src.core.config import get_business_config
from src.fees.models import FeeRuleModel, FeeType
from src.identity.models import UserRole
from src.identity.security import create_token

_PERCENT = Decimal("100")


def _default_rules() -> tuple[tuple[str, str, dict], ...]:
    fees = get_business_config().fees
    return (
        (
            "ELECTROCO",
            "Electricity bill",
            {"fee_type": FeeType.FIXED, "fixed_amount": fees.electricity_water.amount},
        ),
        (
            "AQUACO",
            "Water bill",
            {"fee_type": FeeType.FIXED, "fixed_amount": fees.electricity_water.amount},
        ),
        (
            "TOPUPNET",
            "Mobile top-up",
            {
                "fee_type": FeeType.PERCENTAGE,
                "percentage": (fees.mobile_topup.percentage * _PERCENT).quantize(Decimal("0.01")),
                "min_fee": fees.mobile_topup.min_fee,
            },
        ),
        (
            "NETCO",
            "Internet bill",
            {
                "fee_type": FeeType.TIERED,
                "tier_threshold": fees.internet.threshold,
                "tier_low_fee": fees.internet.low_fee,
                "tier_high_fee": fees.internet.high_fee,
            },
        ),
    )


async def seed_fee_rules(session: AsyncSession) -> int:
    """Add the default fee rule for each seeded catalog service that has none."""
    # The catalog service is its public query interface; a token with the admin
    # role lets it return the seeded services (including inactive ones).
    token = create_token(uuid4(), UserRole.ADMIN)
    added = 0
    for biller_code, service_name, values in _default_rules():
        services = await list_services(session, biller_code, token=token)
        service = next((item for item in services if item.name == service_name), None)
        if service is None:
            continue
        exists = await session.scalar(
            select(FeeRuleModel.id).where(FeeRuleModel.service_id == service.id)
        )
        if exists is not None:
            continue
        session.add(FeeRuleModel(service_id=service.id, **values))
        added += 1
    await session.commit()
    return added


async def main() -> None:
    from src.core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        added = await seed_fee_rules(session)
    print(f"Fees seed: {added} fee rule(s) added.")


if __name__ == "__main__":
    asyncio.run(main())
