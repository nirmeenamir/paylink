"""HC6: TopUpNet calls the callback twice with 'success'.

Required outcome: Payment completes once; the second callback is ignored and logged.
"""

from __future__ import annotations

import logging

import httpx2 as httpx
import pytest
from sqlalchemy import select

from mocks.topupnet.app import create_app
from src.biller_integration.topupnet import TopUpNetAdapter
from src.payment.events import PaymentCompleted
from src.payment.models import Payment, PaymentStatus
from src.payment.ports.biller import BillerResult
from src.payment.services.initiation import create_payment
from src.payment.services.processing import apply_biller_result
from src.shared.money import Money
from tests.fakes.audit import RecordingAuditLog
from tests.fakes.events import RecordingEventPublisher
from tests.fakes.payment import FakeBillerProvider
from tests.hard_cases.payment_support import (
    noop_sleep,
    payment_request,
    seed_biller_service,
    token_for,
    wallet_balances,
    wallet_entries,
)

pytestmark = [pytest.mark.hard_case, pytest.mark.integration, pytest.mark.asyncio]

TOPUP_URL = "http://topupnet-mock:9003"


class ManualCallbackScheduler:
    def __init__(self, handler) -> None:
        self.handler = handler
        self.jobs = []

    def schedule(self, job) -> None:
        self.jobs.append(job)

    async def run_all(self) -> None:
        for job in self.jobs:
            for _ in range(job.copies):
                await self.handler(job.payload)


async def test_hc6_duplicate_callback(
    async_funded_wallet,
    async_session_factory,
    clock,
    caplog,
):
    caplog.set_level(logging.WARNING)
    customer = await async_funded_wallet("1000.00")
    service_id = await seed_biller_service(
        async_session_factory,
        code="TOPUPNET",
        name="Mobile top-up",
        field_name="phone_number",
    )
    publisher = RecordingEventPublisher()
    audit_log = RecordingAuditLog()

    async def handle_callback(payload) -> None:
        callback = adapter.parse_callback(payload)
        result = BillerResult(
            outcome=callback.outcome,
            biller_transaction_id=callback.biller_transaction_id,
            error_code=callback.error_code,
        )
        async with async_session_factory() as session:
            await apply_biller_result(
                session,
                callback.reference,
                result,
                publisher=publisher,
                clock=clock,
                audit_log=audit_log,
            )
            await session.commit()

    scheduler = ManualCallbackScheduler(handle_callback)
    app = create_app(sleep=noop_sleep, scheduler=scheduler)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=TOPUP_URL
    ) as control:
        behavior = await control.post(
            "/_control/behavior",
            json={
                "mode": "duplicate_callback",
                "callback_delay_seconds": 0,
                "callback_result": "success",
            },
        )
        assert behavior.status_code == 200

    adapter = TopUpNetAdapter(
        TOPUP_URL,
        callback_url="http://app.test/callbacks/topupnet",
        timeout=10.0,
        transport=httpx.ASGITransport(app=app),
    )
    provider = FakeBillerProvider({"TOPUPNET": adapter})

    async with async_session_factory() as session:
        created = await create_payment(
            session,
            token_for(customer),
            payment_request(
                service_id,
                amount="50.00",
                fields={"phone_number": "01012345678"},
            ),
            biller_provider=provider,
            publisher=publisher,
            clock=clock,
            audit_log=audit_log,
        )
        await session.commit()

    assert created.state is PaymentStatus.SENT_TO_BILLER
    await scheduler.run_all()

    async with async_session_factory() as session:
        payment = await session.scalar(
            select(Payment).where(Payment.id == created.id)
        )
    assert payment is not None
    assert payment.state is PaymentStatus.COMPLETED
    assert sum(
        isinstance(event, PaymentCompleted) for event in publisher.published
    ) == 1
    assert caplog.records
    entries = await wallet_entries(async_session_factory, customer.id)
    assert len([entry for entry in entries if entry.entry_type == "CHARGE"]) == 1
    available, held = await wallet_balances(async_session_factory, customer.id)
    assert available == Money("947.50")
    assert held == Money("0.00")
