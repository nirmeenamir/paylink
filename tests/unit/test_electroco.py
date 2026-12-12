from __future__ import annotations

import asyncio
import json

import httpx2 as httpx
import pytest

from src.biller_integration.electroco import ElectroCoAdapter
from src.payment.ports.biller import (
    BillerOutcome,
    BillerPaymentRequest,
    BillerUnavailableError,
)
from src.shared.errors import BadRequestError, NotFoundError
from src.shared.money import Money

pytestmark = pytest.mark.unit
BASE_URL = "http://electroco-mock:9001"

def make_adapter(handler) -> ElectroCoAdapter:
    return ElectroCoAdapter(
        BASE_URL,
        api_version="v1",
        timeout=10.0,
        transport=httpx.MockTransport(handler),
    )

def payment_request(reference: str = "PL-20261210-000123") -> BillerPaymentRequest:
    return BillerPaymentRequest(
        reference=reference,
        fields={"meter_number": "10000001"},
        bill_reference="EC-BILL-0001",
        amount=Money("350.00"),
    )

def always(status_code: int, body: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=body if body is not None else {})
    return handler

def raises(exc: Exception):
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc
    return handler

def test_inquire_bill_success_sends_v1_request_and_returns_money():
    seen = []
    def handler(request):
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "meter_number": "10000001",
                "customer_name": "Test Customer One",
                "bill_id": "EC-BILL-0001",
                "amount_due": "350.00",
                "currency": "EGP",
            },
        )
    result = asyncio.run(
        make_adapter(handler).inquire_bill({"meter_number": "10000001"})
    )

    assert seen[0].method == "POST"
    assert seen[0].url.path == "/api/v1/bills/inquiry"
    assert json.loads(seen[0].content) == {"meter_number": "10000001"}
    assert result.bill_amount == Money("350.00")
    assert result.bill_reference == "EC-BILL-0001"
    assert result.customer_name == "Test Customer One"
def test_inquire_bill_unknown_meter_is_not_found_error():
    adapter = make_adapter(always(404, {"error_code": "METER_NOT_FOUND"}))

    with pytest.raises(NotFoundError) as error:
        asyncio.run(adapter.inquire_bill({"meter_number": "99999999"}))

    assert error.value.code == "METER_NOT_FOUND"

def test_inquire_bill_invalid_request_is_bad_request_error():
    adapter = make_adapter(always(400, {"error_code": "INVALID_REQUEST"}))

    with pytest.raises(BadRequestError) as error:
        asyncio.run(adapter.inquire_bill({"meter_number": "x"}))
    assert error.value.code == "INVALID_REQUEST"

def test_inquire_bill_requires_meter_number():
    adapter = make_adapter(always(200, {}))
    with pytest.raises(BadRequestError):
        asyncio.run(adapter.inquire_bill({}))

@pytest.mark.parametrize(
    "handler",
    [
        always(503, {"error_code": "SERVICE_UNAVAILABLE"}),
        raises(httpx.ReadTimeout("too slow")),
        raises(httpx.ConnectError("no route")),
        always(200, {"unexpected": "shape"}),
    ],
    ids=["503", "timeout", "connect-error", "unreadable-answer"],
)
def test_inquire_bill_biller_problem_is_unavailable_error(handler):
    with pytest.raises(BillerUnavailableError):
        asyncio.run(make_adapter(handler).inquire_bill({"meter_number": "10000001"}))

def test_send_payment_confirmed_sends_reference_and_bill_amount_only():
    seen = []
    def handler(request):
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "status": "PAID",
                "reference": "PL-20261210-000123",
                "biller_transaction_id": "EC-TX-000001",
            },
        )
    result = asyncio.run(make_adapter(handler).send_payment(payment_request()))
    assert seen[0].method == "POST"
    assert seen[0].url.path == "/api/v1/payments"
    assert json.loads(seen[0].content) == {
        "reference": "PL-20261210-000123",
        "meter_number": "10000001",
        "amount": "350.00",
    }
    assert result.outcome == BillerOutcome.CONFIRMED
    assert result.biller_transaction_id == "EC-TX-000001"

@pytest.mark.parametrize(
    "error_code", ["AMOUNT_MISMATCH", "BILL_ALREADY_PAID", "METER_SUSPENDED"]
)
def test_send_payment_refused_keeps_the_error_code(error_code):
    adapter = make_adapter(
        always(
            200,
            {"status": "REFUSED", "reference": "PL-1", "error_code": error_code},
        )
    )
    result = asyncio.run(adapter.send_payment(payment_request()))
    assert result.outcome == BillerOutcome.REFUSED
    assert result.error_code == error_code

@pytest.mark.parametrize(
    ("status_code", "error_code"),
    [(404, "METER_NOT_FOUND"), (400, "INVALID_REQUEST")],
)
def test_send_payment_clear_rejection_is_refused(status_code, error_code):
    adapter = make_adapter(always(status_code, {"error_code": error_code}))
    result = asyncio.run(adapter.send_payment(payment_request()))
    assert result.outcome == BillerOutcome.REFUSED
    assert result.error_code == error_code

@pytest.mark.parametrize(
    "handler",
    [
        raises(httpx.ReadTimeout("12 seconds is too slow")),
        raises(httpx.ConnectError("no route")),
        always(503, {"error_code": "SERVICE_UNAVAILABLE"}),
        always(200, {"status": "WHAT"}),
        always(200, {}),
    ],
    ids=["timeout", "connect-error", "503", "unknown-status", "empty-answer"],
)
def test_send_payment_no_clear_answer_is_timeout(handler):
    """Hard case 2: no clear answer means Unknown, never a refund."""
    result = asyncio.run(make_adapter(handler).send_payment(payment_request()))
    assert result.outcome == BillerOutcome.TIMEOUT

def test_send_payment_repeat_uses_the_same_reference():
    """Hard case 1 helper: a retry carries the same reference, so ElectroCo
    (idempotent by reference) records one payment."""
    references = []

    def handler(request):
        references.append(json.loads(request.content)["reference"])
        return httpx.Response(
            200,
            json={
                "status": "PAID",
                "reference": references[-1],
                "biller_transaction_id": "EC-TX-1",
            },
        )

    adapter = make_adapter(handler)
    asyncio.run(adapter.send_payment(payment_request("PL-SAME")))
    asyncio.run(adapter.send_payment(payment_request("PL-SAME")))
    assert references == ["PL-SAME", "PL-SAME"]

def test_query_payment_paid_is_confirmed():
    seen = []
    def handler(request):
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "status": "PAID",
                "reference": "PL-1",
                "biller_transaction_id": "EC-TX-7",
            },
        )
    result = asyncio.run(make_adapter(handler).query_payment("PL-1"))
    assert seen[0].method == "GET"
    assert seen[0].url.path == "/api/v1/payments/PL-1"
    assert result.outcome == BillerOutcome.CONFIRMED
    assert result.biller_transaction_id == "EC-TX-7"

def test_query_payment_refused_keeps_the_error_code():
    adapter = make_adapter(
        always(200, {"status": "REFUSED", "reference": "PL-1", "error_code": "METER_SUSPENDED"})
    )

    result = asyncio.run(adapter.query_payment("PL-1"))
    assert result.outcome == BillerOutcome.REFUSED
    assert result.error_code == "METER_SUSPENDED"
def test_query_payment_never_received_is_not_found():
    adapter = make_adapter(always(404, {"status": "NOT_FOUND", "reference": "PL-1"}))
    result = asyncio.run(adapter.query_payment("PL-1"))
    assert result.outcome == BillerOutcome.NOT_FOUND

def test_query_payment_bare_404_is_not_trusted_as_not_found():
    """A 404 without the NOT_FOUND answer may be a wrong URL, not proof that
    the biller never got the payment. Refunding on that would risk money."""
    result = asyncio.run(make_adapter(always(404, {})).query_payment("PL-1"))
    assert result.outcome == BillerOutcome.TIMEOUT

@pytest.mark.parametrize(
    "handler",
    [raises(httpx.ReadTimeout("slow")), always(503, {"error_code": "SERVICE_UNAVAILABLE"})],
    ids=["timeout", "503"],
)
def test_query_payment_biller_down_stays_unknown(handler):
    result = asyncio.run(make_adapter(handler).query_payment("PL-1"))

    assert result.outcome == BillerOutcome.TIMEOUT

def test_query_payment_reference_is_url_safe():
    seen = []
    def handler(request):
        seen.append(request)
        return httpx.Response(404, json={"status": "NOT_FOUND"})
    asyncio.run(make_adapter(handler).query_payment("a/b c"))
    assert "/api/v1/payments/a%2Fb%20c" in str(seen[0].url)
def test_parse_callback_is_not_supported():
    with pytest.raises(NotImplementedError):
        make_adapter(always(200)).parse_callback({})
def test_adapter_code_is_electroco():
    assert make_adapter(always(200)).code == "ELECTROCO"
def test_unsupported_api_version_is_rejected():
    with pytest.raises(ValueError):
        ElectroCoAdapter(BASE_URL, api_version="v9", timeout=10.0)
