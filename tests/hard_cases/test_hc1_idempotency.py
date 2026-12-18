"""HC1: Duplicate payment (same idempotency key sent twice).

Required outcome: One payment, one charge; the second request returns the first result.
"""

from __future__ import annotations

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


async def test_hc1_idempotency(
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
    data = payment_request(
        service_id,
        idempotency_key="hc1-idempotency",
        fields={"meter_number": "10000001"},
    )
    token = token_for(customer)

    async with async_session_factory() as first_session:
        first = await create_payment(
            first_session,
            token,
            data,
            biller_provider=provider,
            publisher=publisher,
            clock=clock,
            audit_log=audit_log,
        )
        await first_session.commit()

    async with async_session_factory() as second_session:
        second = await create_payment(
            second_session,
            token,
            data,
            biller_provider=provider,
            publisher=publisher,
            clock=clock,
            audit_log=audit_log,
        )
        await second_session.commit()

    assert second.id == first.id
    assert first.state is PaymentStatus.COMPLETED
    assert await count_payments(async_session_factory, customer.id) == 1
    assert len(adapter.calls) == 1
    assert len(publisher.published) == 1
    available, held = await wallet_balances(async_session_factory, customer.id)
    assert available == Money("647.50")
    assert held == Money("0.00")
