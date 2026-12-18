"""The Fees seed: default fee rules for the four catalog-seeded services."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from src.biller_catalog.models import BillerModel, BillerServiceModel
from src.biller_catalog.seed import seed_catalog
from src.fees import build_fee_service
from src.fees.models import FeeRuleModel, FeeType
from src.fees.seed import seed_fee_rules
from src.shared.money import Money

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

TODAY = date(2026, 12, 17)


async def _service_ids(db_session) -> dict[str, object]:
    rows = await db_session.execute(
        select(BillerModel.code, BillerServiceModel.id).join(
            BillerServiceModel, BillerServiceModel.biller_id == BillerModel.id
        )
    )
    return {code: service_id for code, service_id in rows}


async def _rules(db_session) -> dict[object, FeeRuleModel]:
    rows = (await db_session.scalars(select(FeeRuleModel))).all()
    return {row.service_id: row for row in rows}


async def test_seed_adds_the_default_fee_rule_for_each_seeded_service(db_session):
    await seed_catalog(db_session)

    added = await seed_fee_rules(db_session)

    assert added == 4
    ids = await _service_ids(db_session)
    rules = await _rules(db_session)
    assert set(rules) == set(ids.values())

    for biller_code in ("ELECTROCO", "AQUACO"):
        rule = rules[ids[biller_code]]
        assert rule.fee_type is FeeType.FIXED
        assert rule.fixed_amount == Money("2.50")

    mobile = rules[ids["TOPUPNET"]]
    assert mobile.fee_type is FeeType.PERCENTAGE
    assert mobile.percentage == Decimal("1.50")
    assert mobile.min_fee == Money("1.00")

    internet = rules[ids["NETCO"]]
    assert internet.fee_type is FeeType.TIERED
    assert internet.tier_threshold == Money("200.00")
    assert internet.tier_low_fee == Money("2.00")
    assert internet.tier_high_fee == Money("4.00")


async def test_seeded_rules_are_usable_by_the_fee_service(db_session):
    await seed_catalog(db_session)
    await seed_fee_rules(db_session)
    ids = await _service_ids(db_session)
    service = build_fee_service(db_session)

    assert await service.calculate_fee(ids["ELECTROCO"], Money("350.00"), TODAY) == Money(
        "2.50"
    )
    assert await service.calculate_fee(ids["TOPUPNET"], Money("100.00"), TODAY) == Money(
        "1.50"
    )
    assert await service.calculate_fee(ids["TOPUPNET"], Money("50.00"), TODAY) == Money(
        "1.00"
    )
    assert await service.calculate_fee(ids["NETCO"], Money("150.00"), TODAY) == Money(
        "2.00"
    )
    assert await service.calculate_fee(ids["NETCO"], Money("200.00"), TODAY) == Money(
        "2.00"
    )
    assert await service.calculate_fee(ids["NETCO"], Money("250.00"), TODAY) == Money(
        "4.00"
    )


async def test_seed_can_run_again_without_duplicates(db_session):
    await seed_catalog(db_session)
    assert await seed_fee_rules(db_session) == 4

    assert await seed_fee_rules(db_session) == 0
    assert len(await _rules(db_session)) == 4
