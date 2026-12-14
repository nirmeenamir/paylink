"""Tests for the test-only collaborator stubs in ``tests/fakes``."""

from __future__ import annotations

import asyncio
import uuid

import pytest

from src.payment.events import PaymentCompleted
from src.shared.events import DomainEvent
from src.shared.money import Money
from tests.fakes.audit import AuditEntry, RecordingAuditLog
from tests.fakes.events import RecordingEventPublisher
from tests.fakes.fraud import FraudResult, StubFraudChain
from tests.fakes.wallet import StubWalletService, WalletResult

pytestmark = pytest.mark.unit


def test_wallet_stub_records_calls():
    wallet = StubWalletService()
    payment = object()
    commission = object()
    wallet_id = uuid.uuid4()
    agent_id = uuid.uuid4()
    total = Money("352.50")
    amount = Money("350.00")
    fee = Money("2.50")

    assert asyncio.run(wallet.top_up(wallet_id, Money("1000.00"))).ok
    assert asyncio.run(wallet.hold(total, payment)).ok
    assert asyncio.run(wallet.charge(total, amount, fee, payment)).ok
    assert asyncio.run(wallet.release(total, payment)).ok
    assert asyncio.run(wallet.credit_commission(agent_id, commission)).ok

    assert [call.operation for call in wallet.calls] == [
        "top_up",
        "hold",
        "charge",
        "release",
        "credit_commission",
    ]
    assert wallet.top_ups[0].wallet_id == wallet_id
    assert wallet.holds[0].total == total
    assert wallet.holds[0].payment is payment
    assert wallet.charges[0].amount == amount
    assert wallet.charges[0].fee_amount == fee
    assert wallet.releases[0].payment is payment
    assert wallet.commissions[0].agent_id == agent_id
    assert wallet.commissions[0].commission is commission


def test_wallet_stub_returns_configured_failure():
    wallet = StubWalletService(
        hold_result=WalletResult(ok=False, reason="INSUFFICIENT_FUNDS")
    )

    result = asyncio.run(wallet.hold(Money("10.00"), object()))

    assert result.ok is False
    assert result.reason == "INSUFFICIENT_FUNDS"


def test_fraud_stub_returns_queued_results():
    chain = StubFraudChain(
        results=[FraudResult(False, "DAILY_LIMIT"), FraudResult(True)]
    )
    first_payment = object()
    second_payment = object()

    first = asyncio.run(chain.check(first_payment))
    second = asyncio.run(chain.check(second_payment))
    third = asyncio.run(chain.check(object()))

    assert first == FraudResult(False, "DAILY_LIMIT")
    assert second == FraudResult(True)
    assert third == FraudResult(True)
    assert chain.checked[:2] == [first_payment, second_payment]
    assert len(chain.checked) == 3


def test_audit_stub_records_entries():
    audit = RecordingAuditLog()
    entity_id = uuid.uuid4()
    actor_id = uuid.uuid4()

    entry = asyncio.run(
        audit.record(
            action="HOLD",
            entity_type="Payment",
            entity_id=entity_id,
            actor_id=actor_id,
            reason="hold funds",
        )
    )

    assert entry == AuditEntry(
        action="HOLD",
        entity_type="Payment",
        entity_id=entity_id,
        actor_id=actor_id,
        reason="hold funds",
    )
    assert audit.entries == [entry]


def test_event_publisher_records_and_dispatches():
    publisher = RecordingEventPublisher()
    received: list[DomainEvent] = []

    async def handler(event: DomainEvent) -> None:
        received.append(event)

    publisher.subscribe(DomainEvent, handler)
    event = PaymentCompleted(
        payment_id=uuid.uuid4(),
        reference="PL-20261210-000123",
        customer_id=uuid.uuid4(),
        customer_phone="+201000000000",
        biller_code="ELECTROCO",
        amount=Money("350.00"),
        fee_amount=Money("2.50"),
        total=Money("352.50"),
    )

    asyncio.run(publisher.publish(event))

    assert publisher.published == [event]
    assert received == [event]
    assert event.event_id is not None
    assert event.occurred_at.tzinfo is not None
