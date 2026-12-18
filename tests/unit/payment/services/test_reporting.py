from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from src.biller_catalog.models import BillerModel, BillerServiceModel
from src.fees import build_commission_service
from src.payment.models import PaymentStatus
from src.payment.services.reporting import get_daily_totals
from src.shared.money import Money

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

DAY = date(2026, 12, 16)


async def _service_for(db_session, code: str) -> BillerServiceModel:
    biller = BillerModel(code=code, name=code, protocol="REST")
    db_session.add(biller)
    await db_session.flush()
    service = BillerServiceModel(
        biller_id=biller.id,
        name=f"{code} service",
        min_amount=Money("1.00"),
        max_amount=Money("10000.00"),
    )
    db_session.add(service)
    await db_session.flush()
    return service


async def test_daily_totals_completed_payments_commissions_and_sorted_failures(
    db_session,
    add_user,
    add_agent,
    add_payment,
    electricity_service,
):
    customer = await add_user()
    agent = await add_agent()
    other_service = await _service_for(db_session, "AQUACO")
    first = await add_payment(
        customer,
        amount="100.00",
        fee_amount="2.50",
        state=PaymentStatus.COMPLETED,
        agent=agent,
    )
    second = await add_payment(
        customer,
        amount="200.00",
        fee_amount="4.00",
        state=PaymentStatus.COMPLETED,
        agent=agent,
    )
    commissions = build_commission_service(db_session)
    first_commission = await commissions.record(
        payment_id=first.id,
        agent_id=agent.id,
        fee=first.fee_amount,
    )
    second_commission = await commissions.record(
        payment_id=second.id,
        agent_id=agent.id,
        fee=second.fee_amount,
    )
    failed_agent_payment = await add_payment(
        customer,
        fee_amount="2.50",
        state=PaymentStatus.FAILED,
        agent=agent,
        biller_service=electricity_service,
    )
    await commissions.record(
        payment_id=failed_agent_payment.id,
        agent_id=agent.id,
        fee=failed_agent_payment.fee_amount,
    )
    await add_payment(
        customer,
        state=PaymentStatus.FAILED,
        biller_service=electricity_service,
    )
    await add_payment(
        customer,
        state=PaymentStatus.REFUNDED,
        biller_service=electricity_service,
    )
    await add_payment(
        customer,
        state=PaymentStatus.REJECTED,
        biller_service=electricity_service,
    )
    await add_payment(
        customer,
        state=PaymentStatus.FAILED,
        biller_service=electricity_service,
        created_at=datetime(2026, 12, 17, 0, 0, tzinfo=UTC),
    )
    await add_payment(
        customer,
        state=PaymentStatus.FAILED,
        biller_service=other_service,
    )

    totals = await get_daily_totals(db_session, DAY)

    assert totals.report_date == DAY
    assert totals.payments_count == 2
    assert totals.payments_total == Money("300.00")
    assert totals.fees_earned == Money("6.50")
    assert totals.commissions_paid == (
        first_commission.amount + second_commission.amount
    )
    assert [
        (failure.biller_code, failure.failure_count)
        for failure in totals.failures_by_biller
    ] == [("AQUACO", 1), ("ELECTROCO", 3)]


async def test_daily_totals_empty_day_returns_zeroes(db_session):
    totals = await get_daily_totals(db_session, DAY)

    assert totals.report_date == DAY
    assert totals.payments_count == 0
    assert totals.payments_total == Money.zero()
    assert totals.fees_earned == Money.zero()
    assert totals.commissions_paid == Money.zero()
    assert totals.failures_by_biller == []


async def test_daily_totals_uses_a_utc_calendar_day(
    db_session, add_user, add_payment
):
    customer = await add_user()
    await add_payment(
        customer,
        amount="10.00",
        state=PaymentStatus.COMPLETED,
        created_at=datetime(2026, 12, 16, 0, 0, tzinfo=UTC),
    )
    await add_payment(
        customer,
        amount="20.00",
        state=PaymentStatus.COMPLETED,
        created_at=datetime(2026, 12, 16, 23, 59, tzinfo=UTC),
    )
    await add_payment(
        customer,
        amount="40.00",
        state=PaymentStatus.COMPLETED,
        created_at=datetime(2026, 12, 15, 23, 59, tzinfo=UTC),
    )
    await add_payment(
        customer,
        amount="80.00",
        state=PaymentStatus.COMPLETED,
        created_at=datetime(2026, 12, 17, 0, 0, tzinfo=UTC),
    )

    totals = await get_daily_totals(db_session, DAY)

    assert totals.payments_count == 2
    assert totals.payments_total == Money("30.00")
