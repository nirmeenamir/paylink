from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from src.payment import count_since, total_paid_on
from src.payment.models import PaymentStatus
from src.shared.money import Money

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

DAY = date(2026, 12, 16)


def at(hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 12, 16, hour, minute, second, tzinfo=UTC)


async def test_total_paid_on_sums_paid_states_for_the_customer_on_the_day(
    db_session, add_user, add_payment
):
    customer = await add_user()
    other = await add_user()

    for state in (
        PaymentStatus.FUNDS_HELD,
        PaymentStatus.SENT_TO_BILLER,
        PaymentStatus.UNKNOWN,
        PaymentStatus.COMPLETED,
    ):
        await add_payment(customer, amount="10.00", state=state)

    for state in (
        PaymentStatus.INITIATED,
        PaymentStatus.REJECTED,
        PaymentStatus.FAILED,
        PaymentStatus.REFUNDED,
    ):
        await add_payment(customer, amount="500.00", state=state)

    await add_payment(other, amount="500.00", state=PaymentStatus.COMPLETED)
    await add_payment(
        customer,
        amount="500.00",
        state=PaymentStatus.COMPLETED,
        created_at=at(0) - timedelta(seconds=1),
    )
    await add_payment(
        customer,
        amount="500.00",
        state=PaymentStatus.COMPLETED,
        created_at=at(0) + timedelta(days=1),
    )

    assert await total_paid_on(db_session, customer.id, DAY) == Money("40.00")


async def test_total_paid_on_includes_the_whole_utc_day(
    db_session, add_user, add_payment
):
    customer = await add_user()
    await add_payment(
        customer,
        amount="1.00",
        created_at=at(0),
    )
    await add_payment(
        customer,
        amount="2.00",
        created_at=at(0) + timedelta(days=1) - timedelta(microseconds=1),
    )

    assert await total_paid_on(db_session, customer.id, DAY) == Money("3.00")


async def test_total_paid_on_uses_the_bill_amount_not_the_total_with_fees(
    db_session, add_user, add_payment
):
    customer = await add_user()
    await add_payment(
        customer,
        amount="100.00",
        total_amount="102.50",
    )

    assert await total_paid_on(db_session, customer.id, DAY) == Money("100.00")


async def test_total_paid_on_returns_zero_when_nothing_was_paid(
    db_session, add_user
):
    customer = await add_user()

    assert await total_paid_on(db_session, customer.id, DAY) == Money.zero()


async def test_total_paid_on_accepts_a_string_user_id(
    db_session, add_user, add_payment
):
    customer = await add_user()
    await add_payment(customer, amount="15.00")

    assert await total_paid_on(db_session, str(customer.id), DAY) == Money("15.00")


async def test_total_paid_on_rejects_a_non_uuid_user_id(db_session):
    with pytest.raises(ValueError, match="user_id must be a UUID"):
        await total_paid_on(db_session, "sara", DAY)


async def test_count_since_counts_customer_attempts_since_the_moment(
    db_session, add_user, add_payment
):
    customer = await add_user()
    other = await add_user()
    since = at(10)

    await add_payment(
        customer,
        state=PaymentStatus.REJECTED,
        created_at=since,
    )
    await add_payment(
        customer,
        state=PaymentStatus.COMPLETED,
        created_at=since + timedelta(seconds=1),
    )
    await add_payment(
        customer,
        state=PaymentStatus.FUNDS_HELD,
        created_at=since + timedelta(seconds=2),
    )
    await add_payment(
        customer,
        state=PaymentStatus.INITIATED,
        created_at=since + timedelta(seconds=3),
    )
    await add_payment(
        customer,
        state=PaymentStatus.COMPLETED,
        created_at=since - timedelta(seconds=1),
    )
    await add_payment(
        other,
        state=PaymentStatus.COMPLETED,
        created_at=since + timedelta(seconds=1),
    )

    assert await count_since(db_session, customer.id, since) == 3


async def test_count_since_does_not_count_the_current_initiated_attempt(
    db_session, add_user, add_payment
):
    customer = await add_user()
    now = at(10)
    since = now - timedelta(seconds=60)

    for index in range(4):
        await add_payment(
            customer,
            state=PaymentStatus.REJECTED,
            created_at=now - timedelta(seconds=50 - index),
        )
    await add_payment(
        customer,
        state=PaymentStatus.INITIATED,
        created_at=now,
    )

    assert await count_since(db_session, customer.id, since) == 4

    await add_payment(
        customer,
        state=PaymentStatus.COMPLETED,
        created_at=now - timedelta(seconds=10),
    )
    assert await count_since(db_session, customer.id, since) == 5


async def test_count_since_returns_zero_when_there_are_no_attempts(
    db_session, add_user
):
    customer = await add_user()

    assert await count_since(db_session, customer.id, at(10)) == 0


async def test_count_since_accepts_a_string_user_id(
    db_session, add_user, add_payment
):
    customer = await add_user()
    await add_payment(customer, state=PaymentStatus.COMPLETED, created_at=at(10))

    assert await count_since(db_session, str(customer.id), at(9)) == 1


async def test_count_since_rejects_a_non_uuid_user_id(db_session):
    with pytest.raises(ValueError, match="user_id must be a UUID"):
        await count_since(db_session, "sara", at(10))
