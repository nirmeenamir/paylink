from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_unknown_settled_uses_payment_service(monkeypatch) -> None:
    from src.payment.models import PaymentStatus
    from src.payment.ports.biller import BillerOutcome, BillerResult
    from src.reconciliation import adapters

    payment_id = uuid4()
    session = AsyncMock()
    session.scalar.return_value = SimpleNamespace(
        id=payment_id,
        reference="PL-UNKNOWN-2",
        state=PaymentStatus.UNKNOWN,
    )
    publisher = object()
    apply_result = AsyncMock()
    monkeypatch.setattr(
        adapters.payment,
        "apply_biller_result",
        apply_result,
        raising=False,
    )
    resolver = adapters.payment.SqlPaymentResolver(session, publisher=publisher)

    await resolver.confirm_unknown(payment_id, "EC-TX-1")

    apply_result.assert_awaited_once_with(
        session,
        "PL-UNKNOWN-2",
        BillerResult(
            outcome=BillerOutcome.CONFIRMED,
            biller_transaction_id="EC-TX-1",
        ),
        publisher=publisher,
    )


@pytest.mark.asyncio
async def test_unknown_not_settled_uses_payment_service(monkeypatch) -> None:
    from src.payment.models import PaymentStatus
    from src.payment.ports.biller import BillerOutcome, BillerResult
    from src.reconciliation import adapters

    session = AsyncMock()
    session.scalar.return_value = SimpleNamespace(
        reference="PL-UNKNOWN-1",
        state=PaymentStatus.UNKNOWN,
    )
    publisher = object()
    apply_result = AsyncMock()
    monkeypatch.setattr(
        adapters.payment,
        "apply_biller_result",
        apply_result,
        raising=False,
    )
    payment_id = uuid4()
    resolver = adapters.payment.SqlPaymentResolver(session, publisher=publisher)

    await resolver.fail_unknown(payment_id, "not listed in settlement")

    apply_result.assert_awaited_once_with(
        session,
        "PL-UNKNOWN-1",
        BillerResult(
            outcome=BillerOutcome.NOT_FOUND,
            error_code="not listed in settlement",
        ),
        publisher=publisher,
    )
