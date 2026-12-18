from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from src.payment.models import (
    IdempotencyRecord,
    Payment,
    PaymentStatus,
    PaymentStatusHistory,
)
from src.payment.repository import (
    add_status_history,
    completed_payment_summaries_on,
    count_since,
    create_idempotency_record,
    create_payment,
    failed_payment_service_ids_on,
    get_idempotency_record_by_key,
    get_idempotency_record_by_payment_id,
    get_payment_by_id,
    get_payment_by_reference,
    get_payment_for_update,
    get_status_history,
    save_payment,
    total_paid_on,
    update_idempotency_record,
)
from src.shared.money import Money

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

DAY = date(2026, 12, 16)


def new_payment(
    customer_id,
    service_id,
    *,
    reference: str = "PL-TEST-0001",
    idempotency_key: str = "idem-0001",
    state: PaymentStatus = PaymentStatus.INITIATED,
    amount: str = "100.00",
    created_at: datetime | None = None,
) -> Payment:
    return Payment(
        reference=reference,
        idempotency_key=idempotency_key,
        customer_id=customer_id,
        service_id=service_id,
        bill_reference="BILL-0001",
        amount=Money(amount),
        fee_amount=Money("2.50"),
        total_amount=Money(amount) + Money("2.50"),
        state=state,
        created_at=created_at or datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
    )


async def test_create_payment_inserts_and_returns_the_payment(db_session, add_user, service):
    customer = await add_user()

    payment = await create_payment(
        db_session,
        new_payment(customer.id, service.id),
    )

    assert payment.id is not None
    assert payment.reference == "PL-TEST-0001"
    assert await get_payment_by_id(db_session, payment.id) is payment


async def test_create_payment_rejects_duplicate_reference(db_session, add_user, service):
    customer = await add_user()
    await create_payment(db_session, new_payment(customer.id, service.id))

    with pytest.raises(IntegrityError):
        await create_payment(
            db_session,
            new_payment(
                customer.id,
                service.id,
                reference="PL-TEST-0001",
                idempotency_key="idem-0002",
            ),
        )
        await db_session.flush()


async def test_create_payment_rejects_duplicate_idempotency_key(
    db_session, add_user, service
):
    customer = await add_user()
    await create_payment(db_session, new_payment(customer.id, service.id))

    with pytest.raises(IntegrityError):
        await create_payment(
            db_session,
            new_payment(
                customer.id,
                service.id,
                reference="PL-TEST-0002",
                idempotency_key="idem-0001",
            ),
        )
        await db_session.flush()


async def test_get_payment_by_id_returns_none_when_missing(db_session):
    assert await get_payment_by_id(db_session, uuid4()) is None


async def test_get_payment_by_reference_finds_payment(
    db_session, add_user, add_payment
):
    customer = await add_user()
    payment = await add_payment(customer, reference="PL-0001")

    found = await get_payment_by_reference(db_session, "PL-0001")

    assert found is not None
    assert found.id == payment.id


async def test_get_payment_by_reference_returns_none_when_missing(db_session):
    assert await get_payment_by_reference(db_session, "PL-MISSING") is None


async def test_get_payment_for_update_returns_the_payment(
    db_session, add_user, add_payment
):
    customer = await add_user()
    payment = await add_payment(customer)

    found = await get_payment_for_update(db_session, payment.id)

    assert found is not None
    assert found.id == payment.id


async def test_get_payment_for_update_returns_none_when_missing(db_session):
    assert await get_payment_for_update(db_session, uuid4()) is None


async def test_save_payment_persists_changes(db_session, add_user, add_payment):
    customer = await add_user()
    payment = await add_payment(customer, state=PaymentStatus.SENT_TO_BILLER)

    payment.state = PaymentStatus.COMPLETED
    payment.biller_transaction_id = "EC-TX-1"
    saved = await save_payment(db_session, payment)

    assert saved is payment
    assert saved.state is PaymentStatus.COMPLETED
    assert saved.biller_transaction_id == "EC-TX-1"


async def test_add_and_get_status_history_returns_entries_in_order(
    db_session, add_user, add_payment
):
    customer = await add_user()
    payment = await add_payment(customer)
    first = PaymentStatusHistory(
        payment_id=payment.id,
        from_state=PaymentStatus.INITIATED,
        to_state=PaymentStatus.FUNDS_HELD,
        event="fraud_passed",
    )
    second = PaymentStatusHistory(
        payment_id=payment.id,
        from_state=PaymentStatus.FUNDS_HELD,
        to_state=PaymentStatus.SENT_TO_BILLER,
        event="request_sent",
    )

    await add_status_history(db_session, first)
    await add_status_history(db_session, second)
    history = await get_status_history(db_session, payment.id)

    assert [entry.event for entry in history] == ["fraud_passed", "request_sent"]


async def test_idempotency_record_create_and_lookups(db_session, add_user, add_payment):
    customer = await add_user()
    payment = await add_payment(customer)
    record = IdempotencyRecord(
        idempotency_key="idem-record-1",
        payment_id=payment.id,
        response_snapshot={"state": "INITIATED"},
    )

    created = await create_idempotency_record(db_session, record)

    by_key = await get_idempotency_record_by_key(db_session, "idem-record-1")
    by_payment = await get_idempotency_record_by_payment_id(db_session, payment.id)
    assert by_key is created
    assert by_payment is created
    assert by_key.response_snapshot == {"state": "INITIATED"}


async def test_idempotency_lookups_return_none_when_missing(db_session):
    assert await get_idempotency_record_by_key(db_session, "missing") is None
    assert await get_idempotency_record_by_payment_id(db_session, uuid4()) is None


async def test_update_idempotency_record_replaces_the_snapshot(
    db_session, add_user, add_payment
):
    customer = await add_user()
    payment = await add_payment(customer)
    record = await create_idempotency_record(
        db_session,
        IdempotencyRecord(
            idempotency_key="idem-record-2",
            payment_id=payment.id,
            response_snapshot={"state": "INITIATED"},
        ),
    )

    updated = await update_idempotency_record(
        db_session, record, {"state": "COMPLETED"}
    )

    assert updated is record
    assert updated.response_snapshot == {"state": "COMPLETED"}


async def test_total_paid_on_and_count_since_reject_invalid_user_id(db_session):
    with pytest.raises(ValueError):
        await total_paid_on(db_session, "not-a-uuid", DAY)
    with pytest.raises(ValueError):
        await count_since(
            db_session, "not-a-uuid", datetime(2026, 12, 16, tzinfo=UTC)
        )


async def test_total_paid_on_uses_paid_states_only(db_session, add_user, add_payment):
    customer = await add_user()
    await add_payment(customer, amount="10.00", state=PaymentStatus.FUNDS_HELD)
    await add_payment(customer, amount="20.00", state=PaymentStatus.COMPLETED)
    await add_payment(customer, amount="30.00", state=PaymentStatus.REJECTED)

    assert await total_paid_on(db_session, customer.id, DAY) == Money("30.00")


async def test_count_since_excludes_initiated_payments(db_session, add_user, add_payment):
    customer = await add_user()
    since = datetime(2026, 12, 16, 11, 0, tzinfo=UTC)
    await add_payment(customer, state=PaymentStatus.INITIATED)
    await add_payment(customer, state=PaymentStatus.COMPLETED)

    assert await count_since(db_session, customer.id, since) == 1


async def test_completed_payment_summaries_on_uses_completed_payments_in_the_utc_day(
    db_session, add_user, add_payment
):
    customer = await add_user()
    included = await add_payment(
        customer,
        amount="100.00",
        fee_amount="2.50",
        state=PaymentStatus.COMPLETED,
        created_at=datetime(2026, 12, 16, 0, 0, tzinfo=UTC),
    )
    await add_payment(
        customer,
        state=PaymentStatus.COMPLETED,
        created_at=datetime(2026, 12, 15, 23, 59, tzinfo=UTC),
    )
    await add_payment(
        customer,
        state=PaymentStatus.COMPLETED,
        created_at=datetime(2026, 12, 17, 0, 0, tzinfo=UTC),
    )
    await add_payment(customer, state=PaymentStatus.FAILED)

    rows = await completed_payment_summaries_on(db_session, DAY)

    assert rows == [(included.id, Money("100.00"), Money("2.50"))]


async def test_failed_payment_service_ids_on_includes_failed_and_refunded_only(
    db_session, add_user, add_payment
):
    customer = await add_user()
    failed = await add_payment(
        customer,
        state=PaymentStatus.FAILED,
        created_at=datetime(2026, 12, 16, 0, 0, tzinfo=UTC),
    )
    refunded = await add_payment(
        customer,
        state=PaymentStatus.REFUNDED,
        created_at=datetime(2026, 12, 16, 23, 59, tzinfo=UTC),
    )
    await add_payment(customer, state=PaymentStatus.REJECTED)
    await add_payment(customer, state=PaymentStatus.COMPLETED)
    await add_payment(
        customer,
        state=PaymentStatus.FAILED,
        created_at=datetime(2026, 12, 17, 0, 0, tzinfo=UTC),
    )

    service_ids = await failed_payment_service_ids_on(db_session, DAY)

    assert sorted(service_ids) == sorted([failed.service_id, refunded.service_id])
