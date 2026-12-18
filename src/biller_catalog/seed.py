
from __future__ import annotations

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.biller_catalog.domain.catalog import Biller, BillerService, ServiceField
from src.biller_catalog.models import BillerModel, BillerServiceModel, ServiceFieldModel
from src.core.config import get_business_config

_LIMITS = get_business_config().limits
_MIN = _LIMITS.min_payment
_MAX = _LIMITS.max_payment

SEED_BILLERS: tuple[tuple[Biller, BillerService, tuple[ServiceField, ...]], ...] = (
    (
        Biller(code="ELECTROCO", name="ElectroCo", protocol="REST"),
        BillerService(name="Electricity bill", min_amount=_MIN, max_amount=_MAX),
        (
            ServiceField(
                "meter_number", "Meter number", validation_pattern=r"\d{8}"
            ),
        ),
    ),
    (
        Biller(code="AQUACO", name="AquaCo", protocol="SOAP"),
        BillerService(name="Water bill", min_amount=_MIN, max_amount=_MAX),
        (
            ServiceField(
                "subscriber_code", "Subscriber code", validation_pattern=r"\d{8}"
            ),
        ),
    ),
    (
        Biller(code="TOPUPNET", name="TopUpNet", protocol="REST_ASYNC"),
        BillerService(
            name="Mobile top-up", min_amount=_MIN, max_amount=_MAX, has_inquiry=False
        ),
        (
            ServiceField(
                "phone_number",
                "Phone number",
                validation_pattern=r"01[0125]\d{8}",
            ),
        ),
    ),
    (
        Biller(code="NETCO", name="NetCo", protocol="BATCH"),
        BillerService(name="Internet bill", min_amount=_MIN, max_amount=_MAX),
        (
            ServiceField(
                "account_number", "Account number", validation_pattern=r"\d{8}"
            ),
        ),
    ),
)

async def seed_catalog(session: AsyncSession) -> int:
    """Add the billers that are missing. Returns how many were added."""
    added = 0
    for biller, service, fields in SEED_BILLERS:
        exists = await session.scalar(
            select(BillerModel.id).where(BillerModel.code == biller.code)
        )
        if exists:
            continue
        biller_row = BillerModel(
            code=biller.code, name=biller.name, protocol=biller.protocol
        )
        session.add(biller_row)
        await session.flush()
        service_row = BillerServiceModel(
            biller_id=biller_row.id,
            name=service.name,
            min_amount=service.min_amount,
            max_amount=service.max_amount,
            has_inquiry=service.has_inquiry,
        )
        session.add(service_row)
        await session.flush()
        for field in fields:
            session.add(
                ServiceFieldModel(
                    service_id=service_row.id,
                    field_name=field.field_name,
                    field_label=field.field_label,
                    is_required=field.is_required,
                    validation_pattern=field.validation_pattern,
                )
            )
        added += 1
    await session.commit()
    return added

async def main() -> None:
    from src.core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        added = await seed_catalog(session)
    print(f"Biller catalog seed: {added} biller(s) added.")

if __name__ == "__main__":
    asyncio.run(main())
