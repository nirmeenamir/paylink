from __future__ import annotations

from uuid import uuid4

import pytest

from src.payment.domain.idempotency import IdempotencyRecord

pytestmark = pytest.mark.unit


def test_idempotency_record_carries_the_key_payment_and_snapshot():
    record_id = uuid4()
    payment_id = uuid4()
    snapshot = {"id": str(payment_id), "state": "COMPLETED"}

    record = IdempotencyRecord(
        id=record_id,
        idempotency_key="key-1",
        payment_id=payment_id,
        response_snapshot=snapshot,
    )

    assert record.id == record_id
    assert record.idempotency_key == "key-1"
    assert record.payment_id == payment_id
    assert record.response_snapshot == snapshot


def test_idempotency_record_accepts_a_missing_snapshot():
    record = IdempotencyRecord(
        id=uuid4(),
        idempotency_key="key-1",
        payment_id=uuid4(),
        response_snapshot=None,
    )

    assert record.response_snapshot is None
