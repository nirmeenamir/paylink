"""The single-payment limits apply to the bill amount (mock-contracts §11)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from src.fees import build_fee_service
from src.identity.models import UserRole
from src.identity.security import create_token
from src.payment.models import PaymentStatus
from src.payment.repository import total_paid_on
from src.payment.schema import PaymentCreateRequest
from src.payment.services.initiation import create_payment
from src.shared.money import Money
from tests.fakes.payment import ScriptedFraudChain

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


async def _pay(
    db_session,
    customer,
    service,
    clock,
    biller_provider,
    audit_log,
    publisher,
    amount: str,
):
    return await create_payment(
        db_session,
        create_token(customer.id, UserRole.CUSTOMER),
        PaymentCreateRequest(
            idempotency_key=f"idem-{amount}",
            service_id=service.id,
            bill_reference="EC-BILL-0001",
            fields={"meter_number": "10000001"},
            amount=Money(amount),
        ),
        biller_provider=biller_provider,
        publisher=publisher,
        clock=clock,
        fee_service=build_fee_service(db_session),
        fraud_chain=ScriptedFraudChain(),
        audit_log=audit_log,
    )


@pytest.mark.parametrize("amount", ["5.00", "10000.00"])
async def test_limits_allow_bill_amount_at_the_edges(
    db_session,
    funded_customer,
    electricity_service,
    clock,
    biller_provider,
    audit_log,
    publisher,
    amount,
):
    customer = await funded_customer("20000.00")

    payment = await _pay(
        db_session,
        customer,
        electricity_service,
        clock,
        biller_provider,
        audit_log,
        publisher,
        amount,
    )

    assert payment.state is PaymentStatus.COMPLETED


@pytest.mark.parametrize("amount", ["4.99", "10000.01"])
async def test_limits_reject_bill_amount_outside_the_edges(
    db_session,
    funded_customer,
    electricity_service,
    clock,
    biller_provider,
    audit_log,
    publisher,
    amount,
):
    electricity_service.max_amount = Money("20000.00")
    await db_session.flush()
    customer = await funded_customer("20000.00")

    payment = await _pay(
        db_session,
        customer,
        electricity_service,
        clock,
        biller_provider,
        audit_log,
        publisher,
        amount,
    )

    assert payment.state is PaymentStatus.REJECTED
    assert "LIMIT_OR_FRAUD" in (payment.failure_reason or "")


async def test_daily_total_uses_a_utc_calendar_day(db_session, add_user, add_payment):
    customer = await add_user()
    await add_payment(
        customer,
        amount="10.00",
        state=PaymentStatus.COMPLETED,
        created_at=datetime(2026, 12, 16, 23, 59, tzinfo=UTC),
    )
    await add_payment(
        customer,
        amount="20.00",
        state=PaymentStatus.COMPLETED,
        created_at=datetime(2026, 12, 17, 0, 0, tzinfo=UTC),
    )

    assert await total_paid_on(db_session, customer.id, date(2026, 12, 16)) == Money("10.00")
    assert await total_paid_on(db_session, customer.id, date(2026, 12, 17)) == Money("20.00")
