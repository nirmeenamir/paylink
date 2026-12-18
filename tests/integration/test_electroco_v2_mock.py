"""ElectroCo v2 end to end: the real adapter talks to the real ElectroCo mock.

The unit tests in ``tests/unit/test_electroco_v2.py`` play the v2 server with
``MockTransport``. Here the mock from ``mocks/electroco`` is the server, so the
signature, the piaster conversion and the error codes are checked against the
implementation of ``docs/mock-contracts.md`` section 4.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import httpx2 as httpx
import pytest

from mocks.electroco.app import create_app
from src.biller_integration.electroco import ElectroCoAdapter
from src.payment.ports.biller import BillerOutcome, BillerPaymentRequest
from src.shared.money import Money

pytestmark = pytest.mark.integration

BASE_URL = "http://electroco-mock:9001"
SECRET = "integration-test-secret"
NOW = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
REFERENCE = "PL-20261210-000123"


async def _no_sleep(seconds: float) -> None:
    return None


def fixed_clock() -> datetime:
    return NOW


def make_app():
    return create_app(
        clock=fixed_clock,
        sleep=_no_sleep,
        v2_secret=SECRET,
        check_timestamp=True,
    )


def make_adapter(
    app,
    *,
    secret: str = SECRET,
    timestamp: float = NOW.timestamp(),
) -> ElectroCoAdapter:
    return ElectroCoAdapter(
        BASE_URL,
        api_version="v2",
        timeout=10.0,
        secret=secret,
        transport=httpx.ASGITransport(app=app),
        clock=lambda: timestamp,
    )


def payment_request(
    *,
    reference: str = REFERENCE,
    meter: str = "10000001",
    amount: str = "350.00",
) -> BillerPaymentRequest:
    return BillerPaymentRequest(
        reference=reference,
        fields={"meter_number": meter},
        bill_reference="EC-BILL-0001",
        amount=Money(amount),
    )


def test_v2_inquiry_against_the_real_mock():
    app = make_app()

    result = asyncio.run(
        make_adapter(app).inquire_bill({"meter_number": "10000001"})
    )

    assert result.bill_amount == Money("350.00")
    assert result.bill_reference == "EC-BILL-0001"
    assert result.customer_name == "Test Customer One"


def test_v2_payment_and_status_against_the_real_mock():
    app = make_app()

    paid = asyncio.run(make_adapter(app).send_payment(payment_request()))
    status = asyncio.run(make_adapter(app).query_payment(REFERENCE))

    assert paid.outcome == BillerOutcome.CONFIRMED
    assert paid.biller_transaction_id is not None
    assert paid.biller_transaction_id.startswith("EC-TX-")
    assert status.outcome == BillerOutcome.CONFIRMED
    assert status.biller_transaction_id == paid.biller_transaction_id


@pytest.mark.parametrize(
    ("meter", "amount", "error_code"),
    [
        ("10000003", "200.00", "METER_SUSPENDED"),
        ("10000010", "150.00", "BILL_ALREADY_PAID"),
        ("10000001", "349.00", "AMOUNT_MISMATCH"),
    ],
    ids=["suspended-meter", "already-paid", "amount-mismatch"],
)
def test_v2_refusal_keeps_the_mock_error_code(meter, amount, error_code):
    app = make_app()

    result = asyncio.run(
        make_adapter(app).send_payment(payment_request(meter=meter, amount=amount))
    )

    assert result.outcome == BillerOutcome.REFUSED
    assert result.error_code == error_code


def test_v2_unknown_status_query_is_not_found():
    app = make_app()

    result = asyncio.run(
        make_adapter(app).query_payment("PL-20261210-999999")
    )

    assert result.outcome == BillerOutcome.NOT_FOUND


def test_v2_wrong_secret_is_rejected_by_the_mock():
    app = make_app()

    result = asyncio.run(
        make_adapter(app, secret="wrong-secret").send_payment(payment_request())
    )

    assert result.outcome == BillerOutcome.REFUSED
    assert result.error_code == "INVALID_SIGNATURE"


def test_v2_expired_timestamp_is_rejected_by_the_mock():
    app = make_app()

    result = asyncio.run(
        make_adapter(app, timestamp=NOW.timestamp() + 301).send_payment(
            payment_request()
        )
    )

    assert result.outcome == BillerOutcome.REFUSED
    assert result.error_code == "TIMESTAMP_EXPIRED"


def test_v2_mock_down_becomes_timeout():
    async def scenario() -> None:
        app = make_app()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=BASE_URL,
        ) as client:
            response = await client.post(
                "/_control/behavior",
                json={"mode": "down"},
            )
            assert response.status_code == 200

        result = await make_adapter(app).send_payment(payment_request())
        assert result.outcome == BillerOutcome.TIMEOUT

    asyncio.run(scenario())
