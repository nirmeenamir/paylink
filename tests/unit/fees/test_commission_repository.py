"""SQL repository for commissions: the real storage behind CommissionRepository."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from src.fees.domain.config import CommissionConfig
from src.fees.repository import SqlCommissionRepository
from src.shared.money import Money

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


def commission(payment_id=None, **overrides) -> CommissionConfig:
    values = {
        "id": uuid4(),
        "payment_id": payment_id or uuid4(),
        "agent_id": uuid4(),
        "amount": Money("1.00"),
        "rate": Decimal("0.4000"),
    }
    values.update(overrides)
    return CommissionConfig(**values)


async def test_a_commission_is_saved_and_read_back(db_session):
    repo = SqlCommissionRepository(db_session)
    config = commission()
    await repo.save(config)
    assert await repo.get_by_payment(config.payment_id) == config


async def test_unknown_payment_gives_none(db_session):
    assert await SqlCommissionRepository(db_session).get_by_payment(uuid4()) is None


async def test_a_payment_cannot_have_two_commissions(db_session):
    repo = SqlCommissionRepository(db_session)
    payment_id = uuid4()
    first = commission(payment_id)
    await repo.save(first)
    with pytest.raises(IntegrityError):
        await repo.save(commission(payment_id))
    await db_session.rollback()
    assert await repo.get_by_payment(payment_id) is None


async def test_sum_for_payments_is_zero_when_no_payments_are_given(db_session):
    assert await SqlCommissionRepository(db_session).sum_for_payments([]) == Money("0.00")


async def test_sum_for_payments_sums_only_the_given_payments(db_session):
    repo = SqlCommissionRepository(db_session)
    first = commission(amount=Money("1.00"))
    second = commission(amount=Money("2.50"))
    other = commission(amount=Money("9.00"))
    for item in (first, second, other):
        await repo.save(item)

    total = await repo.sum_for_payments([first.payment_id, second.payment_id])

    assert total == Money("3.50")


async def test_sum_for_payments_is_zero_for_unknown_payments(db_session):
    assert await SqlCommissionRepository(db_session).sum_for_payments([uuid4()]) == Money(
        "0.00"
    )
