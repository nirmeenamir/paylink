"""NFR-1 correctness: 100 parallel payment requests on one wallet.

Required outcome: 0 double charges and 0 negative balances.
"""

from __future__ import annotations

import asyncio

import pytest

from src.payment.events import PaymentCompleted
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
    wallet_entries,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

PARALLEL_PAYMENTS = 100


async def test_nfr1_100_parallel_payments_never_make_the_balance_negative(
    async_funded_wallet,
    async_session_factory,
    clock,
):
    customer = await async_funded_wallet("1000.00")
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
    barrier = asyncio.Barrier(PARALLEL_PAYMENTS)

    async def submit(index: int):
        async with async_session_factory() as session:
            await barrier.wait()
            result = await create_payment(
                session,
                token,
                payment_request(
                    service_id,
                    idempotency_key=f"nfr1-key-{index}",
                    bill_reference=f"BILL-NFR1-{index}",
                    fields={"meter_number": "10000001"},
                ),
                biller_provider=provider,
                publisher=publisher,
                clock=clock,
                audit_log=audit_log,
            )
            await session.commit()
            return result

    results = await asyncio.gather(
        *(submit(index) for index in range(PARALLEL_PAYMENTS))
    )

    completed = [result for result in results if result.state is PaymentStatus.COMPLETED]
    rejected = [result for result in results if result.state is PaymentStatus.REJECTED]
    # 1000.00 / (350.00 + 2.50) = 2.83: only two payments fit on this wallet.
    assert len(completed) == 2
    assert len(rejected) == PARALLEL_PAYMENTS - 2
    assert await count_payments(async_session_factory, customer.id) == PARALLEL_PAYMENTS
    assert len(adapter.calls) == 2
    assert sum(isinstance(event, PaymentCompleted) for event in publisher.published) == 2

    available, held = await wallet_balances(async_session_factory, customer.id)
    assert available >= Money("0.00")
    assert held >= Money("0.00")
    assert available == Money("295.00")
    assert held == Money("0.00")

    entries = await wallet_entries(async_session_factory, customer.id)
    charges = [entry for entry in entries if entry.entry_type == "CHARGE"]
    assert len(charges) == 2
    assert sum(entry.amount for entry in charges) == Money("-700.00")
    assert len([entry for entry in entries if entry.entry_type == "HOLD"]) == 4
    assert [entry for entry in entries if entry.entry_type == "HOLD_RELEASE"] == []
