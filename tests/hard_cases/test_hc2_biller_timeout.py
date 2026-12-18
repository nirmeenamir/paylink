"""HC2: ElectroCo answers after 12 seconds.

Required outcome: Payment becomes Unknown, customer is told it is being processed,
money stays HELD.
"""

from __future__ import annotations

import httpx2 as httpx
import pytest

from mocks.electroco.app import create_app
from src.biller_integration.electroco import ElectroCoAdapter
from src.payment.events import PaymentUnknown
from src.payment.models import PaymentStatus
from src.payment.services.initiation import create_payment
from src.shared.money import Money
from tests.fakes.audit import RecordingAuditLog
from tests.fakes.events import RecordingEventPublisher
from tests.fakes.payment import FakeBillerProvider
from tests.hard_cases.payment_support import (
    TimeoutTransport,
    payment_request,
    seed_biller_service,
    token_for,
    wallet_balances,
)

pytestmark = [pytest.mark.hard_case, pytest.mark.integration, pytest.mark.asyncio]

BASE_URL = "http://electroco-mock:9001"


async def test_hc2_biller_timeout(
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
    app = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=BASE_URL
    ) as client:
        behavior = await client.post(
            "/_control/behavior",
            json={"mode": "delay", "delay_seconds": 12},
        )
        assert behavior.status_code == 200

    adapter = ElectroCoAdapter(
        BASE_URL,
        timeout=10.0,
        transport=TimeoutTransport(
            httpx.ASGITransport(app=app),
            timeout=0.1,
        ),
    )
    provider = FakeBillerProvider({"ELECTROCO": adapter})
    publisher = RecordingEventPublisher()
    audit_log = RecordingAuditLog()
    events = []

    async def record(event) -> None:
        events.append(event)

    publisher.subscribe(PaymentUnknown, record)

    async with async_session_factory() as session:
        payment = await create_payment(
            session,
            token_for(customer),
            payment_request(
                service_id,
                fields={"meter_number": "10000001"},
            ),
            biller_provider=provider,
            publisher=publisher,
            clock=clock,
            audit_log=audit_log,
        )
        await session.commit()

    assert payment.state is PaymentStatus.UNKNOWN
    assert any(isinstance(event, PaymentUnknown) for event in events)
    available, held = await wallet_balances(async_session_factory, customer.id)
    assert available == Money("647.50")
    assert held == Money("352.50")
