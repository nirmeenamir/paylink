from __future__ import annotations

import asyncio
import xml.etree.ElementTree as ET

import httpx2 as httpx
import pytest

from src.biller_integration.aquaco import AquaCoAdapter
from src.payment.ports.biller import (
    BillerOutcome,
    BillerPaymentRequest,
    BillerUnavailableError,
)
from src.shared.errors import BadRequestError, NotFoundError
from src.shared.money import Money

pytestmark = pytest.mark.unit

BASE_URL = "http://aquaco-mock:9002"
SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
AQUA_NS = "http://aquaco.example/water"

def make_adapter(handler) -> AquaCoAdapter:
    return AquaCoAdapter(BASE_URL, timeout=10.0, transport=httpx.MockTransport(handler))


def soap(element: str, **children: str) -> str:
    inner = "".join(f"<aqua:{name}>{value}</aqua:{name}>" for name, value in children.items())
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<soapenv:Envelope xmlns:soapenv="{SOAP_NS}" xmlns:aqua="{AQUA_NS}">'
        f"<soapenv:Body><aqua:{element}>{inner}</aqua:{element}></soapenv:Body>"
        "</soapenv:Envelope>"
    )

def xml_answer(element: str, **children: str):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=soap(element, **children))
    return handler

def http_answer(status_code: int, text: str = ""):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, text=text)
    return handler

def raises(exc: Exception):
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc
    return handler

def sent_fields(request: httpx.Request) -> tuple[str, dict[str, str]]:
    """Operation name and its fields, read from the XML we sent."""
    root = ET.fromstring(request.content)
    body = next(node for node in root if node.tag.endswith("Body"))
    operation = next(iter(body))
    name = operation.tag.rsplit("}", 1)[-1]
    return name, {child.tag.rsplit("}", 1)[-1]: child.text for child in operation}

def payment_request(reference: str = "PL-20261210-000124") -> BillerPaymentRequest:
    return BillerPaymentRequest(
        reference=reference,
        fields={"subscriber_code": "20000001"},
        bill_reference="AQ-BILL-0001",
        amount=Money("120.50"),
    )

BILL = {
    "ResultCode": "0000",
    "ResultMessage": "OK",
    "SubscriberName": "Test Subscriber One",
    "BillNumber": "AQ-BILL-0001",
    "BillAmount": "120.50",
}

def test_inquire_bill_success_sends_soap_request_and_returns_money():
    seen = []
    def handler(request):
        seen.append(request)
        return httpx.Response(200, text=soap("GetBillResponse", **BILL))
    result = asyncio.run(
        make_adapter(handler).inquire_bill({"subscriber_code": "20000001"})
    )

    assert seen[0].method == "POST"
    assert seen[0].url.path == "/soap/water"
    assert seen[0].headers["content-type"].startswith("text/xml")
    assert sent_fields(seen[0]) == ("GetBillRequest", {"SubscriberCode": "20000001"})
    assert result.bill_amount == Money("120.50")
    assert result.bill_reference == "AQ-BILL-0001"
    assert result.customer_name == "Test Subscriber One"

def test_inquire_bill_unknown_subscriber_is_not_found_error():
    adapter = make_adapter(
        xml_answer("GetBillResponse", ResultCode="4001", ResultMessage="SUBSCRIBER_NOT_FOUND")
    )

    with pytest.raises(NotFoundError) as error:
        asyncio.run(adapter.inquire_bill({"subscriber_code": "29999999"}))
    assert error.value.code == "SUBSCRIBER_NOT_FOUND"

def test_inquire_bill_requires_subscriber_code():
    with pytest.raises(BadRequestError):
        asyncio.run(make_adapter(http_answer(200)).inquire_bill({}))

def test_inquire_bill_http_400_is_bad_request_error():
    with pytest.raises(BadRequestError):
        asyncio.run(
            make_adapter(http_answer(400)).inquire_bill({"subscriber_code": "x"})
        )

@pytest.mark.parametrize(
    "handler",
    [
        http_answer(503),
        raises(httpx.ReadTimeout("too slow")),
        raises(httpx.ConnectError("no route")),
        xml_answer("GetBillResponse", ResultCode="5000", ResultMessage="INTERNAL_ERROR"),
        http_answer(200, "this is not xml"),
        xml_answer("SomethingElse", ResultCode="0000"),
        xml_answer("GetBillResponse", ResultCode="0000"),
        http_answer(200, '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><x/>'),
    ],
    ids=[
        "503",
        "timeout",
        "connect-error",
        "5000",
        "not-xml",
        "wrong-element",
        "missing-amount",
        "doctype",
    ],
)
def test_inquire_bill_biller_problem_is_unavailable_error(handler):
    with pytest.raises(BillerUnavailableError):
        asyncio.run(make_adapter(handler).inquire_bill({"subscriber_code": "20000001"}))




def test_send_payment_confirmed_sends_bill_amount_and_reference():
    seen = []
    def handler(request):
        seen.append(request)
        return httpx.Response(
            200,
            text=soap(
                "PayBillResponse",
                ResultCode="0000",
                ResultMessage="OK",
                AquaTransactionId="AQ-TX-000001",
            ),
        )

    result = asyncio.run(make_adapter(handler).send_payment(payment_request()))
    assert seen[0].url.path == "/soap/water"
    assert sent_fields(seen[0]) == (
        "PayBillRequest",
        {
            "SubscriberCode": "20000001",
            "BillNumber": "AQ-BILL-0001",
            "PaidAmount": "120.50",
            "TransactionRef": "PL-20261210-000124",
        },
    )
    assert result.outcome == BillerOutcome.CONFIRMED
    assert result.biller_transaction_id == "AQ-TX-000001"

@pytest.mark.parametrize(
    ("result_code", "error_name"),
    [
        ("4001", "SUBSCRIBER_NOT_FOUND"),
        ("4002", "AMOUNT_EXCEEDS_BILL"),
        ("4003", "BILL_ALREADY_PAID"),
        ("4004", "PAYMENT_REJECTED"),
    ],
)
def test_send_payment_refusal_returns_the_error_name(result_code, error_name):
    """Hard case 3: AquaCo refuses with a code, we keep a clear reason."""
    adapter = make_adapter(
        xml_answer("PayBillResponse", ResultCode=result_code, ResultMessage=error_name)
    )

    result = asyncio.run(adapter.send_payment(payment_request()))
    assert result.outcome == BillerOutcome.REFUSED
    assert result.error_code == error_name

def test_send_payment_http_400_is_refused_as_invalid_request():
    result = asyncio.run(make_adapter(http_answer(400)).send_payment(payment_request()))
    assert result.outcome == BillerOutcome.REFUSED
    assert result.error_code == "INVALID_REQUEST"

@pytest.mark.parametrize(
    "handler",
    [
        raises(httpx.ReadTimeout("4 seconds is fine, 12 is not")),
        raises(httpx.ConnectError("no route")),
        http_answer(503),
        xml_answer("PayBillResponse", ResultCode="5000", ResultMessage="INTERNAL_ERROR"),
        xml_answer("PayBillResponse", ResultCode="9999", ResultMessage="???"),
        http_answer(200, "this is not xml"),
        xml_answer("SomethingElse", ResultCode="0000"),
        http_answer(200, '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><x/>'),
    ],
    ids=[
        "timeout",
        "connect-error",
        "503",
        "5000",
        "unknown-code",
        "not-xml",
        "wrong-element",
        "doctype",
    ],
)
def test_send_payment_no_clear_answer_is_timeout(handler):
    """Hard case 2: no clear answer means Unknown, never a refund."""
    result = asyncio.run(make_adapter(handler).send_payment(payment_request()))
    assert result.outcome == BillerOutcome.TIMEOUT

def test_send_payment_requires_subscriber_code_and_bill_reference():
    adapter = make_adapter(http_answer(200))

    with pytest.raises(BadRequestError):
        asyncio.run(
            adapter.send_payment(
                BillerPaymentRequest(
                    reference="PL-1",
                    fields={},
                    bill_reference="AQ-BILL-0001",
                    amount=Money("120.50"),
                )
            )
        )
    with pytest.raises(BadRequestError):
        asyncio.run(
            adapter.send_payment(
                BillerPaymentRequest(
                    reference="PL-1",
                    fields={"subscriber_code": "20000001"},
                    bill_reference=None,
                    amount=Money("120.50"),
                )
            )
        )

def test_send_payment_escapes_special_characters_in_the_xml():
    seen = []
    def handler(request):
        seen.append(request)
        return httpx.Response(
            200,
            text=soap("PayBillResponse", ResultCode="0000", AquaTransactionId="AQ-TX-1"),
        )

    asyncio.run(make_adapter(handler).send_payment(payment_request("PL-<a>&</a>")))
    assert sent_fields(seen[0])[1]["TransactionRef"] == "PL-<a>&</a>"
def test_query_payment_paid_is_confirmed():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(
            200,
            text=soap(
                "PaymentStatusResponse",
                ResultCode="0000",
                ResultMessage="OK",
                Status="PAID",
                AquaTransactionId="AQ-TX-000007",
            ),
        )

    result = asyncio.run(make_adapter(handler).query_payment("PL-1"))

    assert sent_fields(seen[0]) == ("PaymentStatusRequest", {"TransactionRef": "PL-1"})
    assert result.outcome == BillerOutcome.CONFIRMED
    assert result.biller_transaction_id == "AQ-TX-000007"

def test_query_payment_refused():
    adapter = make_adapter(
        xml_answer("PaymentStatusResponse", ResultCode="0000", Status="REFUSED")
    )

    result = asyncio.run(adapter.query_payment("PL-1"))
    assert result.outcome == BillerOutcome.REFUSED
def test_query_payment_never_received_is_not_found():
    """AquaCo answers 0000 with Status NOT_FOUND. It is not an error."""
    adapter = make_adapter(
        xml_answer("PaymentStatusResponse", ResultCode="0000", Status="NOT_FOUND")
    )
    result = asyncio.run(adapter.query_payment("PL-1"))
    assert result.outcome == BillerOutcome.NOT_FOUND


@pytest.mark.parametrize(
    "handler",
    [
        raises(httpx.ReadTimeout("slow")),
        http_answer(503),
        http_answer(400),
        xml_answer("PaymentStatusResponse", ResultCode="5000", Status="PAID"),
        xml_answer("PaymentStatusResponse", ResultCode="0000", Status="WHAT"),
        xml_answer("PaymentStatusResponse", ResultCode="0000"),
        http_answer(200, "this is not xml"),
    ],
    ids=["timeout", "503", "400", "5000", "unknown-status", "no-status", "not-xml"],
)
def test_query_payment_no_clear_answer_stays_unknown(handler):
    result = asyncio.run(make_adapter(handler).query_payment("PL-1"))

    assert result.outcome == BillerOutcome.TIMEOUT
def test_parse_callback_is_not_supported():
    with pytest.raises(NotImplementedError):
        make_adapter(http_answer(200)).parse_callback({})

def test_adapter_code_is_aquaco():
    assert make_adapter(http_answer(200)).code == "AQUACO"
