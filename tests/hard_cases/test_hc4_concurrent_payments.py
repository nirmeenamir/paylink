"""HC4: Two payments from the same wallet at the same moment; balance covers only one.

Required outcome: One succeeds, the other is Rejected; balance never goes negative.
"""

from __future__ import annotations

import asyncio

import pytest

from src.payment.models import PaymentStatus
from src.payment.services.initiation import create_payment
from src.shared.money import Money
from tests.fakes.audit import RecordingAuditLog
from tests.fakes.events import RecordingEventPublisher
from tests.fakes.payment import FakeBillerAdapter, FakeBillerProvider
from tests.hard_cases.payment_support import (
    count_payments,
    payment_request,
    seed_biller_service,
    token_for,
    wallet_balances,
)

pytestmark = [pytest.mark.hard_case, pytest.mark.integration, pytest.mark.asyncio]


async def test_hc4_concurrent_payments(
    async_funded_wallet,
    async_session_factory,
    clock,
):
    customer = await async_funded_wallet("400.00")
    service_id = await seed_biller_service(
        async_session_factory,
        code="ELECTROCO",
        name="Electricity",
        field_name="meter_number",
    )
    adapter = FakeBillerAdapter("ELECTROCO")
    provider = FakeBillerProvider({"ELECTROCO": adapter})
    publisher = RecordingEventPublisher()
    audit_log = RecordingAuditLog()
    token = token_for(customer)
    barrier = asyncio.Barrier(2)

    async def submit(key: str, reference: str):
        async with async_session_factory() as session:
            await barrier.wait()
            result = await create_payment(
                session,
                token,
                payment_request(
                    service_id,
                    idempotency_key=key,
                    bill_reference=reference,
                    fields={"meter_number": "10000001"},
                ),
                biller_provider=provider,
                publisher=publisher,
                clock=clock,
                audit_log=audit_log,
            )
            await session.commit()
            return result

    first, second = await asyncio.gather(
        submit("hc4-key-1", "BILL-HC4-1"),
        submit("hc4-key-2", "BILL-HC4-2"),
    )

    states = {first.state, second.state}
    assert states == {PaymentStatus.COMPLETED, PaymentStatus.REJECTED}
    assert await count_payments(async_session_factory, customer.id) == 2
    assert len(adapter.calls) == 1
    available, held = await wallet_balances(async_session_factory, customer.id)
    assert available >= Money("0.00")
    assert held >= Money("0.00")
    assert available == Money("47.50")
    assert held == Money("0.00")
