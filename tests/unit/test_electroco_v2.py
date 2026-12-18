"""ElectroCo API v2 (the change request): other field names, integer piasters
and signed requests. Only the ElectroCo adapter, its settings and the factory
know about it. Payment still sees Money and BillerResult.

No network: httpx2.MockTransport plays the ElectroCo v2 server, following
docs/mock-contracts.md section 4.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time

import httpx2 as httpx
import pytest

from src.biller_integration.config import BillerSettings
from src.biller_integration.electroco import ElectroCoAdapter
from src.biller_integration.factory import build_default_factory
from src.payment.ports.biller import (
    BillerOutcome,
    BillerPaymentRequest,
    BillerUnavailableError,
)
from src.shared.errors import NotFoundError
from src.shared.money import Money

pytestmark = pytest.mark.unit

BASE_URL = "http://electroco-mock:9001"
SECRET = "unit-test-secret"
NOW = 1_800_000_000


def make_adapter(handler, **overrides) -> ElectroCoAdapter:
    values = {
        "api_version": "v2",
        "timeout": 10.0,
        "secret": SECRET,
        "transport": httpx.MockTransport(handler),
        "clock": lambda: NOW,
    }
    values.update(overrides)
    return ElectroCoAdapter(BASE_URL, **values)


def expected_signature(timestamp: int, body: bytes) -> str:
    message = f"{timestamp}.".encode() + body
    return hmac.new(SECRET.encode(), message, hashlib.sha256).hexdigest()


def always(status_code: int, body: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=body if body is not None else {})

    return handler


def raises(exc: Exception):
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc

    return handler


def payment_request(amount: str = "350.00") -> BillerPaymentRequest:
    return BillerPaymentRequest(
        reference="PL-20261210-000123",
        fields={"meter_number": "10000001"},
        bill_reference="EC-BILL-0001",
        amount=Money(amount),
    )


# --- field names and money -----------------------------------------------------


def test_inquiry_uses_v2_names_and_reads_piasters():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "meter_no": "10000001",
                "customer_name": "Test Customer One",
                "bill_id": "EC-BILL-0001",
                "amount_due_piasters": 35000,
                "currency": "EGP",
            },
        )

    result = asyncio.run(make_adapter(handler).inquire_bill({"meter_number": "10000001"}))

    assert seen[0].url.path == "/api/v2/bills/inquiry"
    assert json.loads(seen[0].content) == {"meter_no": "10000001"}
    assert result.bill_amount == Money("350.00")
    assert result.bill_reference == "EC-BILL-0001"
    assert result.customer_name == "Test Customer One"


def test_payment_sends_v2_names_and_integer_piasters():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(
            200, json={"result": "PAID", "merchant_ref": "PL-1", "tx_id": "EC-TX-000001"}
        )

    result = asyncio.run(make_adapter(handler).send_payment(payment_request()))

    body = json.loads(seen[0].content)
    assert seen[0].url.path == "/api/v2/payments"
    assert body == {
        "merchant_ref": "PL-20261210-000123",
        "meter_no": "10000001",
        "amount_piasters": 35000,
    }
    assert isinstance(body["amount_piasters"], int)
    assert result.outcome == BillerOutcome.CONFIRMED
    assert result.biller_transaction_id == "EC-TX-000001"


@pytest.mark.parametrize(
    ("amount", "piasters"), [("350.00", 35000), ("350.05", 35005), ("5.00", 500), ("0.99", 99)]
)
def test_amounts_are_converted_to_piasters_without_rounding_errors(amount, piasters):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"result": "PAID", "tx_id": "T"})

    asyncio.run(make_adapter(handler).send_payment(payment_request(amount)))

    assert seen[0]["amount_piasters"] == piasters


def test_payment_sends_the_bill_amount_only_never_the_fee():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"result": "PAID", "tx_id": "T"})

    asyncio.run(make_adapter(handler).send_payment(payment_request("350.00")))

    assert seen[0]["amount_piasters"] == 35000  # not 35250 (350.00 + 2.50 fee)


# --- signature -------------------------------------------------------------------


def test_every_post_is_signed_over_the_exact_body():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"result": "PAID", "tx_id": "T"})

    asyncio.run(make_adapter(handler).send_payment(payment_request()))

    request = seen[0]
    assert request.headers["X-Timestamp"] == str(NOW)
    assert request.headers["X-Signature"] == expected_signature(NOW, request.content)


def test_a_get_is_signed_over_an_empty_body():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"result": "PAID", "tx_id": "T"})

    asyncio.run(make_adapter(handler).query_payment("PL-1"))

    assert seen[0].url.path == "/api/v2/payments/PL-1"
    assert seen[0].headers["X-Signature"] == expected_signature(NOW, b"")


def test_the_timestamp_is_the_real_system_time_by_default():
    """The fake clock of the tests is for business rules. ElectroCo checks the
    signature time against its own clock, so the adapter must use real time."""
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"result": "PAID", "tx_id": "T"})

    adapter = ElectroCoAdapter(
        BASE_URL,
        api_version="v2",
        timeout=10.0,
        secret=SECRET,
        transport=httpx.MockTransport(handler),
    )
    asyncio.run(adapter.send_payment(payment_request()))

    assert abs(int(seen[0].headers["X-Timestamp"]) - time.time()) < 5


def test_v1_requests_are_not_signed():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"status": "PAID", "biller_transaction_id": "T"})

    adapter = ElectroCoAdapter(
        BASE_URL, api_version="v1", timeout=10.0, transport=httpx.MockTransport(handler)
    )
    asyncio.run(adapter.send_payment(payment_request()))

    assert "X-Signature" not in seen[0].headers
    assert "X-Timestamp" not in seen[0].headers


def test_v2_needs_a_secret():
    with pytest.raises(ValueError):
        ElectroCoAdapter(BASE_URL, api_version="v2", timeout=10.0)


# --- answers ------------------------------------------------------------------------


@pytest.mark.parametrize("error", ["AMOUNT_MISMATCH", "BILL_ALREADY_PAID", "METER_SUSPENDED"])
def test_refusal_keeps_the_v2_error_code(error):
    adapter = make_adapter(always(200, {"result": "REFUSED", "merchant_ref": "PL-1", "error": error}))

    result = asyncio.run(adapter.send_payment(payment_request()))

    assert result.outcome == BillerOutcome.REFUSED
    assert result.error_code == error


@pytest.mark.parametrize(
    ("status_code", "body", "code"),
    [
        (404, {"error": "METER_NOT_FOUND"}, "METER_NOT_FOUND"),
        (400, {"error": "INVALID_REQUEST"}, "INVALID_REQUEST"),
        (401, {"error": "INVALID_SIGNATURE"}, "INVALID_SIGNATURE"),
        (401, {"error": "TIMESTAMP_EXPIRED"}, "TIMESTAMP_EXPIRED"),
    ],
)
def test_clear_rejection_is_refused_with_the_code(status_code, body, code):
    """A rejected request was not processed, so the money can be released."""
    result = asyncio.run(make_adapter(always(status_code, body)).send_payment(payment_request()))

    assert result.outcome == BillerOutcome.REFUSED
    assert result.error_code == code


@pytest.mark.parametrize(
    "handler",
    [
        raises(httpx.ReadTimeout("12 seconds is too slow")),
        raises(httpx.ConnectError("no route")),
        always(503, {"error": "SERVICE_UNAVAILABLE"}),
        always(200, {"result": "WHAT"}),
        always(200, {"status": "PAID"}),  # a v1 answer is not a clear v2 answer
    ],
    ids=["timeout", "connect-error", "503", "unknown-result", "v1-shaped-answer"],
)
def test_no_clear_answer_is_timeout(handler):
    result = asyncio.run(make_adapter(handler).send_payment(payment_request()))

    assert result.outcome == BillerOutcome.TIMEOUT


def test_query_payment_statuses():
    paid = make_adapter(always(200, {"result": "PAID", "merchant_ref": "PL-1", "tx_id": "EC-TX-7"}))
    refused = make_adapter(
        always(200, {"result": "REFUSED", "merchant_ref": "PL-1", "error": "METER_SUSPENDED"})
    )
    never = make_adapter(always(404, {"result": "NOT_FOUND", "merchant_ref": "PL-1"}))
    bare_404 = make_adapter(always(404, {}))
    down = make_adapter(always(503, {"error": "SERVICE_UNAVAILABLE"}))

    assert asyncio.run(paid.query_payment("PL-1")).outcome == BillerOutcome.CONFIRMED
    assert asyncio.run(paid.query_payment("PL-1")).biller_transaction_id == "EC-TX-7"
    assert asyncio.run(refused.query_payment("PL-1")).error_code == "METER_SUSPENDED"
    assert asyncio.run(never.query_payment("PL-1")).outcome == BillerOutcome.NOT_FOUND
    assert asyncio.run(bare_404.query_payment("PL-1")).outcome == BillerOutcome.TIMEOUT
    assert asyncio.run(down.query_payment("PL-1")).outcome == BillerOutcome.TIMEOUT


def test_inquiry_errors():
    unknown = make_adapter(always(404, {"error": "METER_NOT_FOUND"}))
    bad_signature = make_adapter(always(401, {"error": "INVALID_SIGNATURE"}))
    no_amount = make_adapter(always(200, {"bill_id": "B"}))

    with pytest.raises(NotFoundError) as error:
        asyncio.run(unknown.inquire_bill({"meter_number": "99999999"}))
    assert error.value.code == "METER_NOT_FOUND"
    with pytest.raises(BillerUnavailableError):
        asyncio.run(bad_signature.inquire_bill({"meter_number": "10000001"}))
    with pytest.raises(BillerUnavailableError):
        asyncio.run(no_amount.inquire_bill({"meter_number": "10000001"}))


# --- the rest of PayLink does not change -------------------------------------------


def test_v1_and_v2_give_payment_the_same_result():
    """Payment cannot tell the versions apart."""
    v1 = ElectroCoAdapter(
        BASE_URL,
        api_version="v1",
        timeout=10.0,
        transport=httpx.MockTransport(
            always(200, {"status": "PAID", "biller_transaction_id": "EC-TX-1"})
        ),
    )
    v2 = make_adapter(always(200, {"result": "PAID", "tx_id": "EC-TX-1"}))

    assert asyncio.run(v1.send_payment(payment_request())) == asyncio.run(
        v2.send_payment(payment_request())
    )


def test_the_version_is_chosen_by_configuration_only():
    settings = BillerSettings(electroco_api_version="v2", electroco_v2_secret=SECRET)

    adapter = build_default_factory(settings, 10.0).get("ELECTROCO")

    assert adapter.api_version == "v2"
    assert adapter.api_url.endswith("/api/v2")


def test_v2_without_a_secret_fails_when_the_adapter_is_built():
    settings = BillerSettings(electroco_api_version="v2", electroco_v2_secret="")

    with pytest.raises(ValueError):
        build_default_factory(settings, 10.0).get("ELECTROCO")


def test_the_secret_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("ELECTROCO_V2_SECRET", "from-env")

    assert BillerSettings().electroco_v2_secret == "from-env"
