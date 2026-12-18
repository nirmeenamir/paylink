"""CommissionService: records the agent's commission once per completed payment."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from src.fees.domain.commission import CommissionService
from src.shared.money import Money
from tests.fakes.fees_repos import InMemoryCommissionRepository

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

RATE = Decimal("0.40")


@pytest.fixture
def repo() -> InMemoryCommissionRepository:
    return InMemoryCommissionRepository()


@pytest.fixture
def service(repo) -> CommissionService:
    return CommissionService(commissions=repo, rate=RATE)


async def test_commission_is_40_percent_of_the_fee(service):
    record = await service.record(payment_id=uuid4(), agent_id=uuid4(), fee=Money("2.50"))
    assert record.amount == Money("1.00")
    assert record.rate == RATE


async def test_no_fee_means_no_commission(service):
    record = await service.record(payment_id=uuid4(), agent_id=uuid4(), fee=Money("0.00"))
    assert record.amount == Money("0.00")


async def test_the_record_is_stored(service, repo):
    saved = await service.record(payment_id=uuid4(), agent_id=uuid4(), fee=Money("2.50"))
    assert await repo.get_by_payment(saved.payment_id) == saved


async def test_recording_the_same_payment_twice_keeps_one_commission(service, repo):
    payment_id = uuid4()
    first = await service.record(payment_id=payment_id, agent_id=uuid4(), fee=Money("2.50"))
    second = await service.record(payment_id=payment_id, agent_id=uuid4(), fee=Money("2.50"))
    assert second == first
    assert len(repo.saved) == 1


async def test_negative_fee_is_rejected(service):
    with pytest.raises(ValueError):
        await service.record(payment_id=uuid4(), agent_id=uuid4(), fee=Money("-1.00"))


@pytest.mark.parametrize("rate", ["-0.1", "1.1"])
async def test_rate_must_be_between_0_and_1(repo, rate):
    with pytest.raises(ValueError):
        CommissionService(commissions=repo, rate=Decimal(rate))


async def test_total_for_payments_is_zero_when_no_payments_are_given(service, repo):
    assert await service.total_for_payments([]) == Money("0.00")
    assert repo.sum_calls == []


async def test_total_for_payments_sums_only_the_given_payments(service, repo):
    first = await service.record(payment_id=uuid4(), agent_id=uuid4(), fee=Money("2.50"))
    second = await service.record(payment_id=uuid4(), agent_id=uuid4(), fee=Money("5.00"))
    await service.record(payment_id=uuid4(), agent_id=uuid4(), fee=Money("7.50"))

    total = await service.total_for_payments([first.payment_id, second.payment_id])

    assert total == Money("3.00")
    assert repo.sum_calls == [[first.payment_id, second.payment_id]]
