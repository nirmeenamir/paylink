import csv
from collections.abc import Generator
from datetime import UTC, datetime
from decimal import Decimal
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient
from httpx import Response as ClientResponse

from mocks.aquaco.app import create_app
from mocks.aquaco.xml_io import AQUA_NS, SOAPENV_NS
from mocks.common.state import MockState
from tests.mocks.conftest import FixedClock

TEST_DATE = "2026-12-10"
AquacoFixture = tuple[TestClient, MockState, FixedClock, list[float]]
_NS = {"soapenv": SOAPENV_NS, "aqua": AQUA_NS}


@pytest.fixture
def aquaco_app() -> Generator[AquacoFixture, None, None]:
    clock = FixedClock(datetime(2026, 12, 10, 9, 30, tzinfo=UTC))
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    app = create_app(clock=clock, sleep=fake_sleep, random_delay=lambda: 3.0, fast=False)
    client = TestClient(app)
    try:
        yield client, app.state.mock_state, clock, sleeps
    finally:
        client.close()


def _envelope(operation: str, fields: list[tuple[str, str]]) -> bytes:
    children = "".join(
        f"<aqua:{name}>{value}</aqua:{name}>" for name, value in fields
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<soapenv:Envelope xmlns:soapenv="{SOAPENV_NS}" xmlns:aqua="{AQUA_NS}">'
        f"<soapenv:Body><aqua:{operation}>{children}</aqua:{operation}></soapenv:Body>"
        "</soapenv:Envelope>"
    ).encode()


def _post(
    client: TestClient,
    operation: str,
    fields: list[tuple[str, str]],
) -> ClientResponse:
    return client.post(
        "/soap/water",
        content=_envelope(operation, fields),
        headers={"content-type": "text/xml"},
    )


def _get_bill(client: TestClient, subscriber_code: str = "20000001") -> ClientResponse:
    return _post(client, "GetBillRequest", [("SubscriberCode", subscriber_code)])


def _pay(
    client: TestClient,
    reference: str,
    subscriber_code: str = "20000001",
    amount: str = "120.50",
    bill_number: str = "AQ-BILL-0001",
) -> ClientResponse:
    return _post(
        client,
        "PayBillRequest",
        [
            ("SubscriberCode", subscriber_code),
            ("BillNumber", bill_number),
            ("PaidAmount", amount),
            ("TransactionRef", reference),
        ],
    )


def _status(client: TestClient, reference: str) -> ClientResponse:
    return _post(client, "PaymentStatusRequest", [("TransactionRef", reference)])


def _values(response: ClientResponse, operation: str) -> dict[str, str]:
    root = ElementTree.fromstring(response.content)
    operation_element = root.find(f"soapenv:Body/aqua:{operation}", _NS)
    assert operation_element is not None
    return {
        child.tag.rsplit("}", 1)[-1]: child.text or ""
        for child in operation_element
    }


def _set_behavior(client: TestClient, **behavior: object) -> None:
    response = client.post("/_control/behavior", json=behavior)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_get_bill_happy_path_and_unknown_subscriber(aquaco_app: AquacoFixture) -> None:
    client, _, _, _ = aquaco_app
    response = _get_bill(client)
    root = ElementTree.fromstring(response.content)
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/xml; charset=utf-8"
    assert root.tag == f"{{{SOAPENV_NS}}}Envelope"
    assert root.find("soapenv:Body/aqua:GetBillResponse", _NS) is not None
    assert _values(response, "GetBillResponse") == {
        "ResultCode": "0000",
        "ResultMessage": "OK",
        "SubscriberName": "Test Subscriber One",
        "BillNumber": "AQ-BILL-0001",
        "BillAmount": "120.50",
    }
    unknown = _get_bill(client, "29999999")
    assert unknown.status_code == 200
    assert _values(unknown, "GetBillResponse") == {
        "ResultCode": "4001",
        "ResultMessage": "SUBSCRIBER_NOT_FOUND",
    }
    second = _get_bill(client, "20000002")
    assert _values(second, "GetBillResponse")["SubscriberName"] == "Test Subscriber Two"


@pytest.mark.parametrize(
    ("reference", "amount", "subscriber_code", "result_code", "message"),
    [
        ("paid", "120.50", "20000001", "0000", "OK"),
        ("equal", "120.50", "20000001", "0000", "OK"),
        ("partial", "100.00", "20000001", "0000", "OK"),
        ("zero", "0.00", "20000001", "0000", "OK"),
        ("too-much", "120.51", "20000001", "4002", "AMOUNT_EXCEEDS_BILL"),
        ("already-paid", "90.00", "20000002", "4003", "BILL_ALREADY_PAID"),
    ],
)
def test_pay_bill_results_and_amount_rules(
    aquaco_app: AquacoFixture,
    reference: str,
    amount: str,
    subscriber_code: str,
    result_code: str,
    message: str,
) -> None:
    client, state, _, _ = aquaco_app
    response = _pay(
        client,
        reference,
        subscriber_code=subscriber_code,
        amount=amount,
        bill_number="not-checked",
    )
    assert response.status_code == 200
    values = _values(response, "PayBillResponse")
    assert values["ResultCode"] == result_code
    assert values["ResultMessage"] == message
    payment = state.payments[reference]
    assert payment.amount == Decimal(amount)
    assert payment.details == {
        "subscriber_code": subscriber_code,
        "bill_number": "not-checked",
    }
    if result_code == "0000":
        assert values["AquaTransactionId"].startswith("AQ-TX-")
    else:
        assert "AquaTransactionId" not in values


def test_unknown_subscriber_payment_is_not_recorded(aquaco_app: AquacoFixture) -> None:
    client, state, _, _ = aquaco_app
    response = _pay(client, "unknown-subscriber", subscriber_code="29999999")
    assert response.status_code == 200
    assert _values(response, "PayBillResponse") == {
        "ResultCode": "4001",
        "ResultMessage": "SUBSCRIBER_NOT_FOUND",
    }
    assert "unknown-subscriber" not in state.payments


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not xml",
        b"<!DOCTYPE x><x/>",
        b"<!doctype x><x/>",
        b"<notEnvelope/>",
        (
            f'<soapenv:Envelope xmlns:soapenv="{SOAPENV_NS}"/>'
        ).encode(),
        (
            f'<soapenv:Envelope xmlns:soapenv="{SOAPENV_NS}">'
            "<soapenv:Body/></soapenv:Envelope>"
        ).encode(),
        _envelope("UnknownRequest", [("x", "y")]),
        _envelope("PaymentStatusRequest", []),
        _envelope("GetBillRequest", []),
        _envelope("GetBillRequest", [("SubscriberCode", "")]),
        _envelope(
            "PayBillRequest",
            [
                ("SubscriberCode", "20000001"),
                ("PaidAmount", "120.50"),
                ("TransactionRef", "missing-bill-number"),
            ],
        ),
        _envelope(
            "PayBillRequest",
            [
                ("SubscriberCode", "20000001"),
                ("BillNumber", "B"),
                ("PaidAmount", "120.5"),
                ("TransactionRef", "bad-amount"),
            ],
        ),
        _envelope(
            "PayBillRequest",
            [
                ("SubscriberCode", "20000001"),
                ("BillNumber", "B"),
                ("PaidAmount", "120.50"),
                ("TransactionRef", "x" * 65),
            ],
        ),
    ],
)
def test_malformed_requests_return_empty_400(aquaco_app: AquacoFixture, body: bytes) -> None:
    client, _, _, sleeps = aquaco_app
    response = client.post("/soap/water", content=body)
    assert response.status_code == 400
    assert response.content == b""
    assert sleeps == []


def test_xml_content_type_is_not_validated(aquaco_app: AquacoFixture) -> None:
    client, _, _, _ = aquaco_app
    response = client.post(
        "/soap/water",
        content=_envelope("GetBillRequest", [("SubscriberCode", "20000001")]),
        headers={"content-type": "application/octet-stream"},
    )
    assert response.status_code == 200


def test_payment_accepts_64_character_reference(aquaco_app: AquacoFixture) -> None:
    client, state, _, _ = aquaco_app
    reference = "x" * 64
    assert _pay(client, reference).status_code == 200
    assert reference in state.payments


def test_payment_is_idempotent_and_does_not_consume_id(aquaco_app: AquacoFixture) -> None:
    client, state, _, _ = aquaco_app
    first = _pay(client, "same-reference")
    duplicate = _pay(client, "same-reference")
    assert first.content == duplicate.content
    assert len(state.payments) == 1
    assert state.payments["same-reference"].biller_transaction_id == "AQ-TX-000001"
    next_payment = _pay(client, "next-reference")
    assert _values(next_payment, "PayBillResponse")["AquaTransactionId"] == "AQ-TX-000002"


def test_payment_status_has_paid_refused_and_not_found(aquaco_app: AquacoFixture) -> None:
    client, _, _, _ = aquaco_app
    paid = _pay(client, "paid")
    paid_transaction_id = _values(paid, "PayBillResponse")["AquaTransactionId"]
    assert paid_transaction_id == "AQ-TX-000001"
    _pay(client, "refused", amount="121.00")
    for reference, status in (
        ("paid", "PAID"),
        ("refused", "REFUSED"),
        ("missing", "NOT_FOUND"),
    ):
        response = _status(client, reference)
        assert response.status_code == 200
        status_element = ElementTree.fromstring(response.content).find(
            "soapenv:Body/aqua:PaymentStatusResponse",
            _NS,
        )
        assert status_element is not None
        expected_names = ["ResultCode", "ResultMessage", "Status"]
        expected_values = {
            "ResultCode": "0000",
            "ResultMessage": "OK",
            "Status": status,
        }
        if status == "PAID":
            expected_names.append("AquaTransactionId")
            expected_values["AquaTransactionId"] = paid_transaction_id
        else:
            assert status_element.find("aqua:AquaTransactionId", _NS) is None
        assert [
            child.tag.rsplit("}", 1)[-1] for child in status_element
        ] == expected_names
        assert _values(response, "PaymentStatusResponse") == expected_values


def test_normal_delay_applies_to_all_operations_and_fast_modes(
    aquaco_app: AquacoFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _, _, sleeps = aquaco_app
    _get_bill(client)
    _pay(client, "normal-delay")
    _status(client, "normal-delay")
    assert sleeps == [3.0, 3.0, 3.0]

    fast_sleeps: list[float] = []

    async def fake_fast_sleep(seconds: float) -> None:
        fast_sleeps.append(seconds)

    fast_app = create_app(
        sleep=fake_fast_sleep,
        random_delay=lambda: 3.0,
        fast=True,
    )
    with TestClient(fast_app) as fast_client:
        _get_bill(fast_client)
        _pay(fast_client, "fast")
        _status(fast_client, "fast")
    assert fast_sleeps == []

    monkeypatch.setenv("AQUACO_FAST", "TrUe")
    env_sleeps: list[float] = []

    async def fake_env_sleep(seconds: float) -> None:
        env_sleeps.append(seconds)

    env_app = create_app(
        sleep=fake_env_sleep,
        random_delay=lambda: 3.0,
        fast=None,
    )
    with TestClient(env_app) as env_client:
        _get_bill(env_client)
        _pay(env_client, "env-fast")
        _status(env_client, "env-fast")
    assert env_sleeps == []


@pytest.mark.parametrize(
    ("normal_delay_seconds", "expected_sleeps"),
    [(0, []), (1.5, [1.5]), (None, [3.0])],
)
def test_runtime_normal_delay_setting(
    aquaco_app: AquacoFixture,
    normal_delay_seconds: float | None,
    expected_sleeps: list[float],
) -> None:
    client, _, _, sleeps = aquaco_app
    _set_behavior(
        client,
        mode="normal",
        normal_delay_seconds=normal_delay_seconds,
    )
    _get_bill(client)
    assert sleeps == expected_sleeps


@pytest.mark.parametrize(("fast", "expected"), [(False, [3.0]), (True, [])])
def test_reset_restores_startup_normal_delay(
    fast: bool,
    expected: list[float],
) -> None:
    clock = FixedClock()
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    app = create_app(
        clock=clock,
        sleep=fake_sleep,
        random_delay=lambda: 3.0,
        fast=fast,
    )
    with TestClient(app) as client:
        _set_behavior(client, mode="normal", normal_delay_seconds=1.5)
        response = client.post("/_control/reset")
        assert response.status_code == 200
        _get_bill(client)
    assert sleeps == expected


def test_down_affects_all_business_requests_but_not_health(aquaco_app: AquacoFixture) -> None:
    client, _, _, sleeps = aquaco_app
    _set_behavior(client, mode="down")
    for response in (
        _get_bill(client),
        _pay(client, "down"),
        _status(client, "down"),
    ):
        assert response.status_code == 503
        assert response.json() == {"error_code": "SERVICE_UNAVAILABLE"}
    assert sleeps == []
    assert client.get("/health").status_code == 200


def test_delay_payment_records_before_wait_and_delay_all_applies_to_get_bill(
    aquaco_app: AquacoFixture,
) -> None:
    client, state, _, sleeps = aquaco_app
    _set_behavior(client, mode="delay")
    paid = _pay(client, "delayed")
    assert paid.status_code == 200
    assert sleeps == [12]
    assert state.payments["delayed"].final_result == "PAID"
    delayed_status = _values(_status(client, "delayed"), "PaymentStatusResponse")
    assert delayed_status["Status"] == "PAID"
    assert delayed_status["AquaTransactionId"] == state.payments[
        "delayed"
    ].biller_transaction_id
    assert sleeps == [12, 3.0]

    _get_bill(client)
    assert sleeps[-1] == 3.0
    _set_behavior(client, mode="delay", delay_seconds=12, applies_to="all")
    _get_bill(client)
    assert sleeps[-1] == 12


@pytest.mark.parametrize(
    ("recorded_result", "expected_status"),
    [("paid", "PAID"), ("refused", "REFUSED")],
)
def test_drop_response_records_without_answer(
    aquaco_app: AquacoFixture,
    recorded_result: str,
    expected_status: str,
) -> None:
    client, state, _, sleeps = aquaco_app
    _set_behavior(client, mode="drop_response", recorded_result=recorded_result)
    response = _pay(client, f"dropped-{recorded_result}")
    assert response.status_code == 504
    assert response.content == b""
    assert sleeps == [30]
    assert state.request_log[-1].response_status is None
    status_values = _values(
        _status(client, f"dropped-{recorded_result}"),
        "PaymentStatusResponse",
    )
    assert status_values["Status"] == expected_status
    if expected_status == "PAID":
        assert status_values["AquaTransactionId"] == state.payments[
            f"dropped-{recorded_result}"
        ].biller_transaction_id
    else:
        assert "AquaTransactionId" not in status_values

    _set_behavior(client, mode="drop_response")
    assert _get_bill(client).status_code == 200


def test_drop_request_does_not_record(aquaco_app: AquacoFixture) -> None:
    client, state, _, sleeps = aquaco_app
    _set_behavior(client, mode="drop_request")
    response = _pay(client, "not-received")
    assert response.status_code == 504
    assert response.content == b""
    assert sleeps == [30]
    assert "not-received" not in state.payments
    assert state.request_log[-1].response_status is None
    assert _values(_status(client, "not-received"), "PaymentStatusResponse")["Status"] == (
        "NOT_FOUND"
    )


def test_refuse_mode_is_payment_only_and_uses_contract_error_code(
    aquaco_app: AquacoFixture,
) -> None:
    client, state, _, sleeps = aquaco_app
    _set_behavior(client, mode="refuse")
    refused = _pay(client, "refused")
    assert _values(refused, "PayBillResponse") == {
        "ResultCode": "4004",
        "ResultMessage": "PAYMENT_REJECTED",
    }
    _set_behavior(client, mode="refuse", error_code="4004")
    another = _pay(client, "refused-explicit")
    assert _values(another, "PayBillResponse")["ResultCode"] == "4004"
    assert _get_bill(client).status_code == 200
    assert _values(_status(client, "unknown"), "PaymentStatusResponse")["Status"] == (
        "NOT_FOUND"
    )
    assert state.payments["refused"].final_result == "REFUSED"
    assert sleeps == [3.0, 3.0, 3.0, 3.0]


def test_down_after_dropped_response_makes_status_unavailable(
    aquaco_app: AquacoFixture,
) -> None:
    client, _, _, _ = aquaco_app
    _set_behavior(client, mode="drop_response")
    assert _pay(client, "unknown-outcome").status_code == 504
    _set_behavior(client, mode="down")
    status = _status(client, "unknown-outcome")
    assert status.status_code == 503
    assert status.json() == {"error_code": "SERVICE_UNAVAILABLE"}


def test_duplicate_callback_mode_is_rejected(aquaco_app: AquacoFixture) -> None:
    client, _, _, _ = aquaco_app
    response = client.post(
        "/_control/behavior",
        json={"mode": "duplicate_callback"},
    )
    assert response.status_code == 400
    assert response.json() == {
        "error_code": "INVALID_REQUEST",
        "detail": "mode not supported by this mock",
    }


def test_settlement_lists_only_paid_payments(aquaco_app: AquacoFixture) -> None:
    client, _, _, _ = aquaco_app
    _pay(client, "settled", amount="100.00")
    _pay(client, "refused", amount="121.00")
    response = client.get("/_control/settlement", params={"date": TEST_DATE})
    assert response.status_code == 200
    rows = list(csv.DictReader(response.text.splitlines()))
    assert rows == [
        {
            "biller_code": "AQUACO",
            "biller_transaction_id": "AQ-TX-000001",
            "reference": "settled",
            "amount": "100.00",
            "status": "PAID",
            "paid_at": "2026-12-10T09:30:00Z",
        }
    ]


def test_request_log_extracts_pay_reference_and_not_get_bill_reference(
    aquaco_app: AquacoFixture,
) -> None:
    client, state, _, _ = aquaco_app
    _pay(client, "logged-reference")
    _get_bill(client)
    assert state.request_log[0].reference == "logged-reference"
    assert isinstance(state.request_log[0].body, str)
    assert state.request_log[0].body.startswith("<?xml")
    assert state.request_log[1].reference is None
    assert isinstance(state.request_log[1].body, str)
