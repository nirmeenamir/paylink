

from __future__ import annotations

import asyncio
import json

import httpx2 as httpx
import pytest

from src.biller_integration.topupnet import TopUpNetAdapter
from src.payment.ports.biller import BillerOutcome, BillerPaymentRequest
from src.shared.errors import BadRequestError
from src.shared.money import Money

pytestmark = pytest.mark.unit

BASE_URL = "http://topupnet-mock:9003"
CALLBACK_URL = "http://app:8000/callbacks/topupnet"


def make_adapter(handler=None) -> TopUpNetAdapter:
    return TopUpNetAdapter(
        BASE_URL,
        callback_url=CALLBACK_URL,
        timeout=10.0,
        transport=httpx.MockTransport(handler) if handler else None,
    )


def always(status_code: int, body: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=body if body is not None else {})

    return handler


def raises(exc: Exception):
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc

    return handler


def topup_request(reference: str = "PL-20261210-000125") -> BillerPaymentRequest:
    return BillerPaymentRequest(
        reference=reference,
        fields={"phone_number": "01012345678"},
        bill_reference=None,
        amount=Money("50.00"),
    )


# --- no bill inquiry ------------------------------------------------------


def test_inquire_bill_is_not_supported():
    with pytest.raises(BadRequestError) as error:
        asyncio.run(make_adapter().inquire_bill({"phone_number": "01012345678"}))

    assert error.value.code == "INQUIRY_NOT_SUPPORTED"


# --- create top-up (FR-9, FR-14) -----------------------------------------


def test_send_payment_accepted_is_pending_and_sends_callback_url():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(
            202,
            json={
                "status": "ACCEPTED",
                "reference": "PL-20261210-000125",
                "topupnet_id": "TN-000001",
            },
        )

    result = asyncio.run(make_adapter(handler).send_payment(topup_request()))

    assert seen[0].method == "POST"
    assert seen[0].url.path == "/api/topup"
    assert json.loads(seen[0].content) == {
        "reference": "PL-20261210-000125",
        "phone_number": "01012345678",
        "amount": "50.00",
        "callback_url": CALLBACK_URL,
    }
    assert result.outcome == BillerOutcome.PENDING
    assert result.biller_transaction_id == "TN-000001"


@pytest.mark.parametrize(
    "error_code", ["INVALID_PHONE", "INVALID_REQUEST", "OPERATOR_REJECTED"]
)
def test_send_payment_clear_rejection_is_refused_with_the_code(error_code):
    adapter = make_adapter(always(400, {"error_code": error_code}))

    result = asyncio.run(adapter.send_payment(topup_request()))

    assert result.outcome == BillerOutcome.REFUSED
    assert result.error_code == error_code


def test_send_payment_rejection_without_a_code_still_has_a_reason():
    result = asyncio.run(make_adapter(always(400)).send_payment(topup_request()))

    assert result.outcome == BillerOutcome.REFUSED
    assert result.error_code == "REQUEST_REJECTED"


@pytest.mark.parametrize(
    "handler",
    [
        raises(httpx.ReadTimeout("no 202 arrived")),
        raises(httpx.ConnectError("no route")),
        always(503, {"error_code": "SERVICE_UNAVAILABLE"}),
        always(200, {"status": "WHAT"}),
        always(202, {}),
        always(404, {}),
    ],
    ids=["timeout", "connect-error", "503", "unknown-status", "empty-answer", "404"],
)
def test_send_payment_no_clear_answer_is_timeout(handler):
    """TopUpNet may have recorded the top-up even if the 202 never arrived.
    The payment stays Unknown, and the callback or the status query settles it."""
    result = asyncio.run(make_adapter(handler).send_payment(topup_request()))

    assert result.outcome == BillerOutcome.TIMEOUT


def test_send_payment_requires_phone_number():
    request = BillerPaymentRequest(
        reference="PL-1", fields={}, bill_reference=None, amount=Money("50.00")
    )

    with pytest.raises(BadRequestError):
        asyncio.run(make_adapter(always(202)).send_payment(request))


def test_send_payment_repeat_uses_the_same_reference():
    references = []

    def handler(request):
        references.append(json.loads(request.content)["reference"])
        return httpx.Response(
            202,
            json={"status": "ACCEPTED", "reference": references[-1], "topupnet_id": "TN-1"},
        )

    adapter = make_adapter(handler)
    asyncio.run(adapter.send_payment(topup_request("PL-SAME")))
    asyncio.run(adapter.send_payment(topup_request("PL-SAME")))

    assert references == ["PL-SAME", "PL-SAME"]


# --- status query, used by the Unknown retries (FR-13) -------------------


@pytest.mark.parametrize(
    ("status", "outcome"),
    [
        ("SUCCESS", BillerOutcome.CONFIRMED),
        ("FAILED", BillerOutcome.REFUSED),
        ("PENDING", BillerOutcome.PENDING),
    ],
)
def test_query_payment_known_statuses(status, outcome):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(
            200, json={"status": status, "reference": "PL-1", "topupnet_id": "TN-7"}
        )

    result = asyncio.run(make_adapter(handler).query_payment("PL-1"))

    assert seen[0].method == "GET"
    assert seen[0].url.path == "/api/topup/PL-1"
    assert result.outcome == outcome


def test_query_payment_success_keeps_the_biller_transaction_id():
    adapter = make_adapter(
        always(200, {"status": "SUCCESS", "reference": "PL-1", "topupnet_id": "TN-7"})
    )

    result = asyncio.run(adapter.query_payment("PL-1"))

    assert result.biller_transaction_id == "TN-7"


def test_query_payment_never_received_is_not_found():
    adapter = make_adapter(always(404, {"status": "NOT_FOUND"}))

    result = asyncio.run(adapter.query_payment("PL-1"))

    assert result.outcome == BillerOutcome.NOT_FOUND


def test_query_payment_bare_404_is_not_trusted_as_not_found():
    result = asyncio.run(make_adapter(always(404, {})).query_payment("PL-1"))

    assert result.outcome == BillerOutcome.TIMEOUT


@pytest.mark.parametrize(
    "handler",
    [
        raises(httpx.ReadTimeout("slow")),
        always(503, {"error_code": "SERVICE_UNAVAILABLE"}),
        always(200, {"status": "WHAT"}),
        always(200, {}),
    ],
    ids=["timeout", "503", "unknown-status", "empty-answer"],
)
def test_query_payment_no_clear_answer_stays_unknown(handler):
    result = asyncio.run(make_adapter(handler).query_payment("PL-1"))

    assert result.outcome == BillerOutcome.TIMEOUT


def test_query_payment_reference_is_url_safe():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(404, json={"status": "NOT_FOUND"})

    asyncio.run(make_adapter(handler).query_payment("a/b c"))

    assert "/api/topup/a%2Fb%20c" in str(seen[0].url)


# --- callback (FR-14, hard case 6) ---------------------------------------


def test_parse_callback_success():
    callback = make_adapter().parse_callback(
        {
            "reference": "PL-20261210-000125",
            "topupnet_id": "TN-000001",
            "status": "SUCCESS",
            "timestamp": "2026-12-10T09:33:00Z",
        }
    )

    assert callback.reference == "PL-20261210-000125"
    assert callback.outcome == BillerOutcome.CONFIRMED
    assert callback.biller_transaction_id == "TN-000001"
    assert callback.error_code is None


def test_parse_callback_failed_keeps_the_error_code():
    callback = make_adapter().parse_callback(
        {
            "reference": "PL-1",
            "topupnet_id": "TN-1",
            "status": "FAILED",
            "error_code": "OPERATOR_REJECTED",
            "timestamp": "2026-12-10T09:33:00Z",
        }
    )

    assert callback.outcome == BillerOutcome.REFUSED
    assert callback.error_code == "OPERATOR_REJECTED"


def test_parse_callback_failed_without_a_code():
    callback = make_adapter().parse_callback({"reference": "PL-1", "status": "FAILED"})

    assert callback.outcome == BillerOutcome.REFUSED
    assert callback.error_code is None


def test_parse_callback_twice_gives_the_same_result():
    """Hard case 6: the second callback is identical. Reading it must not fail
    or change anything, so Payment can ignore the repeat."""
    payload = {"reference": "PL-1", "topupnet_id": "TN-1", "status": "SUCCESS"}
    adapter = make_adapter()

    assert adapter.parse_callback(payload) == adapter.parse_callback(payload)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"status": "SUCCESS"},
        {"reference": "", "status": "SUCCESS"},
        {"reference": 123, "status": "SUCCESS"},
        {"reference": "PL-1"},
        {"reference": "PL-1", "status": "PENDING"},
        {"reference": "PL-1", "status": "success"},
    ],
    ids=[
        "empty",
        "no-reference",
        "blank-reference",
        "reference-not-text",
        "no-status",
        "pending",
        "lowercase-status",
    ],
)
def test_parse_callback_invalid_message_is_bad_request(payload):
    with pytest.raises(BadRequestError) as error:
        make_adapter().parse_callback(payload)

    assert error.value.code == "INVALID_CALLBACK"


def test_adapter_code_is_topupnet():
    assert make_adapter().code == "TOPUPNET"
