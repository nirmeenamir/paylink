from collections.abc import Generator
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from httpx import Response as ClientResponse

from mocks.common.state import MockState
from mocks.electroco.app import create_app
from tests.mocks.conftest import FixedClock

TEST_DATE = "2026-12-10"
ElectroCoFixture = tuple[TestClient, MockState, FixedClock, list[float]]


@pytest.fixture
def electroco_app() -> Generator[ElectroCoFixture, None, None]:
    clock = FixedClock(datetime(2026, 12, 10, 9, 30, tzinfo=UTC))
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    app = create_app(clock=clock, sleep=fake_sleep)
    client = TestClient(app)
    try:
        yield client, app.state.mock_state, clock, sleeps
    finally:
        client.close()


def _set_behavior(client: TestClient, **behavior: object) -> None:
    response = client.post("/_control/behavior", json=behavior)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def _pay(
    client: TestClient,
    reference: str,
    meter_number: str = "10000001",
    amount: str = "350.00",
) -> ClientResponse:
    return client.post(
        "/api/v1/payments",
        json={
            "reference": reference,
            "meter_number": meter_number,
            "amount": amount,
        },
    )


def test_inquiry_returns_exact_contract_answer_and_ignores_extra_fields(
    electroco_app: ElectroCoFixture,
) -> None:
    client, _, _, _ = electroco_app
    response = client.post(
        "/api/v1/bills/inquiry",
        json={"meter_number": "10000001", "ignored": "value"},
    )
    assert response.status_code == 200
    assert response.json() == {
        "meter_number": "10000001",
        "customer_name": "Test Customer One",
        "bill_id": "EC-BILL-0001",
        "amount_due": "350.00",
        "currency": "EGP",
    }


def test_inquiry_rejects_unknown_missing_and_non_json_requests(
    electroco_app: ElectroCoFixture,
) -> None:
    client, _, _, _ = electroco_app
    unknown = client.post(
        "/api/v1/bills/inquiry",
        json={"meter_number": "99999999"},
    )
    missing = client.post("/api/v1/bills/inquiry", json={})
    non_json = client.post(
        "/api/v1/bills/inquiry",
        content="not json",
        headers={"content-type": "application/json"},
    )
    assert unknown.status_code == 404
    assert unknown.json() == {"error_code": "METER_NOT_FOUND"}
    assert missing.status_code == non_json.status_code == 400
    assert missing.json() == non_json.json() == {"error_code": "INVALID_REQUEST"}


@pytest.mark.parametrize(
    ("meter_number", "customer_name", "bill_id", "amount_due"),
    [
        ("10000003", "Test Customer Three", "EC-BILL-0003", "200.00"),
        ("10000010", "Test Customer Ten", "EC-BILL-0010", "150.00"),
    ],
)
def test_inquiry_works_for_payment_refusal_meters(
    electroco_app: ElectroCoFixture,
    meter_number: str,
    customer_name: str,
    bill_id: str,
    amount_due: str,
) -> None:
    client, _, _, _ = electroco_app
    response = client.post(
        "/api/v1/bills/inquiry",
        json={"meter_number": meter_number},
    )
    assert response.status_code == 200
    assert response.json() == {
        "meter_number": meter_number,
        "customer_name": customer_name,
        "bill_id": bill_id,
        "amount_due": amount_due,
        "currency": "EGP",
    }


def test_payment_paid_has_exact_answer_and_records_reusable_bill(
    electroco_app: ElectroCoFixture,
) -> None:
    client, state, _, _ = electroco_app
    response = client.post(
        "/api/v1/payments",
        json={
            "reference": "pay-1",
            "meter_number": "10000001",
            "amount": "350.00",
            "ignored": "value",
        },
    )
    assert response.status_code == 200
    assert response.json() == {
        "status": "PAID",
        "reference": "pay-1",
        "biller_transaction_id": "EC-TX-000001",
    }
    payment = state.payments["pay-1"]
    assert payment.amount == Decimal("350.00")
    assert payment.final_result == "PAID"
    assert payment.error_code is None
    assert payment.details == {"meter_number": "10000001"}
    assert _pay(client, "pay-2").json()["status"] == "PAID"


def test_payment_refuses_amount_mismatch_and_zero_amount_is_business_refusal(
    electroco_app: ElectroCoFixture,
) -> None:
    client, state, _, _ = electroco_app
    mismatch = _pay(client, "mismatch", amount="350.01")
    zero = _pay(client, "zero", amount="0.00")
    assert mismatch.status_code == zero.status_code == 200
    assert mismatch.json() == {
        "status": "REFUSED",
        "reference": "mismatch",
        "error_code": "AMOUNT_MISMATCH",
    }
    assert zero.json() == {
        "status": "REFUSED",
        "reference": "zero",
        "error_code": "AMOUNT_MISMATCH",
    }
    assert state.payments["zero"].amount == Decimal("0.00")
    assert state.payments["zero"].biller_transaction_id is None


@pytest.mark.parametrize(
    ("meter_number", "amount", "error_code"),
    [
        ("10000003", "200.00", "METER_SUSPENDED"),
        ("10000010", "150.00", "BILL_ALREADY_PAID"),
    ],
)
def test_natural_meter_refusals(
    electroco_app: ElectroCoFixture,
    meter_number: str,
    amount: str,
    error_code: str,
) -> None:
    client, state, _, _ = electroco_app
    response = _pay(client, f"refused-{meter_number}", meter_number, amount)
    assert response.status_code == 200
    assert response.json() == {
        "status": "REFUSED",
        "reference": f"refused-{meter_number}",
        "error_code": error_code,
    }
    assert state.payments[f"refused-{meter_number}"].biller_transaction_id is None


def test_payment_unknown_meter_is_not_found(electroco_app: ElectroCoFixture) -> None:
    client, _, _, _ = electroco_app
    response = _pay(client, "unknown-meter", "99999999", "350.00")
    assert response.status_code == 404
    assert response.json() == {"error_code": "METER_NOT_FOUND"}


def test_payment_rejects_non_json_and_non_object_bodies(
    electroco_app: ElectroCoFixture,
) -> None:
    client, _, _, _ = electroco_app
    non_json = client.post(
        "/api/v1/payments",
        content="not json",
        headers={"content-type": "application/json"},
    )
    non_object = client.post("/api/v1/payments", json=["not", "an", "object"])
    assert non_json.status_code == non_object.status_code == 400
    assert non_json.json() == non_object.json() == {"error_code": "INVALID_REQUEST"}


@pytest.mark.parametrize(
    ("payload", "reference"),
    [
        ({"reference": "bad-amount", "meter_number": "10000001", "amount": 350}, "bad-amount"),
        (
            {"reference": "bad-amount", "meter_number": "10000001", "amount": "350.0"},
            "bad-amount",
        ),
        (
            {"reference": "bad-amount", "meter_number": "10000001", "amount": "-1.00"},
            "bad-amount",
        ),
        (
            {"reference": "bad-amount", "meter_number": "10000001", "amount": 350.00},
            "bad-amount",
        ),
        ({"meter_number": "10000001", "amount": "350.00"}, None),
        (
            {"reference": "x" * 65, "meter_number": "10000001", "amount": "350.00"},
            "x" * 65,
        ),
    ],
)
def test_payment_rejects_invalid_request_fields(
    electroco_app: ElectroCoFixture,
    payload: dict[str, object],
    reference: str | None,
) -> None:
    client, _, _, _ = electroco_app
    response = client.post("/api/v1/payments", json=payload)
    assert response.status_code == 400
    assert response.json() == {"error_code": "INVALID_REQUEST"}
    if reference is not None:
        assert reference not in client.app.state.mock_state.payments


def test_payment_accepts_reference_of_64_characters(
    electroco_app: ElectroCoFixture,
) -> None:
    client, _, _, _ = electroco_app
    reference = "x" * 64
    response = _pay(client, reference)
    assert response.status_code == 200
    assert response.json() == {
        "status": "PAID",
        "reference": reference,
        "biller_transaction_id": "EC-TX-000001",
    }


def test_payment_is_idempotent_without_consuming_an_id(
    electroco_app: ElectroCoFixture,
) -> None:
    client, state, _, _ = electroco_app
    first = _pay(client, "same-reference")
    duplicate = _pay(client, "same-reference")
    assert first.json() == duplicate.json()
    assert len(state.payments) == 1
    assert state.payments["same-reference"].biller_transaction_id == "EC-TX-000001"

    next_payment = _pay(client, "next-reference")
    assert next_payment.json()["biller_transaction_id"] == "EC-TX-000002"


def test_payment_status_returns_paid_refused_and_not_found(
    electroco_app: ElectroCoFixture,
) -> None:
    client, _, _, _ = electroco_app
    _pay(client, "paid")
    _pay(client, "refused", amount="350.01")
    paid = client.get("/api/v1/payments/paid")
    refused = client.get("/api/v1/payments/refused")
    missing = client.get("/api/v1/payments/never-received")
    assert paid.status_code == 200
    assert paid.json() == {
        "status": "PAID",
        "reference": "paid",
        "biller_transaction_id": "EC-TX-000001",
    }
    assert refused.status_code == 200
    assert refused.json() == {
        "status": "REFUSED",
        "reference": "refused",
        "error_code": "AMOUNT_MISMATCH",
    }
    assert missing.status_code == 404
    assert missing.json() == {
        "status": "NOT_FOUND",
        "reference": "never-received",
    }


def test_down_affects_business_endpoints_but_not_health(
    electroco_app: ElectroCoFixture,
) -> None:
    client, state, _, _ = electroco_app
    _set_behavior(client, mode="down")
    inquiry = client.post("/api/v1/bills/inquiry", json={"meter_number": "10000001"})
    payment = _pay(client, "down-payment")
    status = client.get("/api/v1/payments/down-payment")
    assert inquiry.status_code == payment.status_code == status.status_code == 503
    assert inquiry.json() == payment.json() == status.json() == {
        "error_code": "SERVICE_UNAVAILABLE"
    }
    assert client.get("/health").status_code == 200
    assert state.request_log[-1].response_status == 503


def test_delay_records_before_wait_and_status_confirms_payment(
    electroco_app: ElectroCoFixture,
) -> None:
    client, state, _, sleeps = electroco_app
    _set_behavior(client, mode="delay")
    response = _pay(client, "delayed")
    assert response.status_code == 200
    assert response.json() == {
        "status": "PAID",
        "reference": "delayed",
        "biller_transaction_id": "EC-TX-000001",
    }
    assert sleeps == [12]
    assert state.payments["delayed"].final_result == "PAID"
    assert client.get("/api/v1/payments/delayed").json()["status"] == "PAID"
    assert sleeps == [12]


def test_delay_seconds_can_be_overridden(electroco_app: ElectroCoFixture) -> None:
    client, _, _, sleeps = electroco_app
    _set_behavior(client, mode="delay", delay_seconds=4)
    assert _pay(client, "custom-delay").status_code == 200
    assert sleeps == [4]


def test_delay_only_affects_inquiry_and_status_when_applies_to_all(
    electroco_app: ElectroCoFixture,
) -> None:
    client, _, _, sleeps = electroco_app
    _set_behavior(client, mode="delay")
    assert client.post(
        "/api/v1/bills/inquiry",
        json={"meter_number": "10000001"},
    ).status_code == 200
    assert sleeps == []

    _set_behavior(client, mode="delay", delay_seconds=5, applies_to="all")
    client.post("/api/v1/bills/inquiry", json={"meter_number": "10000001"})
    client.get("/api/v1/payments/unknown")
    assert sleeps == [5, 5]


@pytest.mark.parametrize(
    ("recorded_result", "expected_status", "expected_body"),
    [
        (
            "paid",
            200,
            {"status": "PAID", "reference": "dropped", "biller_transaction_id": "EC-TX-000001"},
        ),
        (
            "refused",
            200,
            {"status": "REFUSED", "reference": "dropped", "error_code": "METER_SUSPENDED"},
        ),
    ],
)
def test_drop_response_records_configured_result_but_logs_no_response(
    electroco_app: ElectroCoFixture,
    recorded_result: str,
    expected_status: int,
    expected_body: dict[str, object],
) -> None:
    client, state, _, sleeps = electroco_app
    _set_behavior(
        client,
        mode="drop_response",
        recorded_result=recorded_result,
    )
    response = _pay(client, "dropped")
    assert response.status_code == 504
    assert response.content == b""
    assert sleeps == [30]
    assert state.request_log[-1].response_status is None
    status = client.get("/api/v1/payments/dropped")
    assert status.status_code == expected_status
    assert status.json() == expected_body


def test_drop_response_refusal_accepts_custom_error_code(
    electroco_app: ElectroCoFixture,
) -> None:
    client, _, _, _ = electroco_app
    _set_behavior(
        client,
        mode="drop_response",
        recorded_result="refused",
        error_code="CUSTOM_REFUSAL",
    )
    assert _pay(client, "custom-dropped").status_code == 504
    response = client.get("/api/v1/payments/custom-dropped")
    assert response.json() == {
        "status": "REFUSED",
        "reference": "custom-dropped",
        "error_code": "CUSTOM_REFUSAL",
    }


def test_drop_request_does_not_record_payment_and_status_is_not_found(
    electroco_app: ElectroCoFixture,
) -> None:
    client, state, _, sleeps = electroco_app
    _set_behavior(client, mode="drop_request")
    response = _pay(client, "not-received")
    assert response.status_code == 504
    assert response.content == b""
    assert "not-received" not in state.payments
    assert state.request_log[-1].response_status is None
    assert sleeps == [30]
    status = client.get("/api/v1/payments/not-received")
    assert status.status_code == 404
    assert status.json() == {"status": "NOT_FOUND", "reference": "not-received"}


@pytest.mark.parametrize("error_code", [None, "CUSTOM_REFUSAL"])
def test_refuse_mode_only_affects_payment_creation(
    electroco_app: ElectroCoFixture,
    error_code: str | None,
) -> None:
    client, _, _, sleeps = electroco_app
    behavior: dict[str, object] = {"mode": "refuse"}
    if error_code is not None:
        behavior["error_code"] = error_code
    _set_behavior(client, **behavior)
    response = _pay(client, f"refused-{error_code}")
    expected_error = error_code or "METER_SUSPENDED"
    assert response.json() == {
        "status": "REFUSED",
        "reference": f"refused-{error_code}",
        "error_code": expected_error,
    }
    assert client.post(
        "/api/v1/bills/inquiry",
        json={"meter_number": "10000001"},
    ).status_code == 200
    status = client.get("/api/v1/payments/unknown")
    assert status.status_code == 404
    assert status.json() == {"status": "NOT_FOUND", "reference": "unknown"}
    assert sleeps == []


def test_unknown_outcome_then_down_makes_status_unavailable(
    electroco_app: ElectroCoFixture,
) -> None:
    client, _, _, _ = electroco_app
    _set_behavior(client, mode="drop_response")
    assert _pay(client, "unknown-outcome").status_code == 504
    _set_behavior(client, mode="down")
    status = client.get("/api/v1/payments/unknown-outcome")
    assert status.status_code == 503
    assert status.json() == {"error_code": "SERVICE_UNAVAILABLE"}


def test_duplicate_callback_mode_is_not_supported(
    electroco_app: ElectroCoFixture,
) -> None:
    client, _, _, _ = electroco_app
    response = client.post(
        "/_control/behavior",
        json={"mode": "duplicate_callback"},
    )
    assert response.status_code == 400
    assert response.json() == {
        "error_code": "INVALID_REQUEST",
        "detail": "mode not supported by this mock",
    }


def test_settlement_csv_lists_only_paid_payments_with_contract_header(
    electroco_app: ElectroCoFixture,
) -> None:
    client, _, _, _ = electroco_app
    _pay(client, "settled")
    _pay(client, "not-settled", amount="350.01")
    response = client.get("/_control/settlement", params={"date": TEST_DATE})
    assert response.status_code == 200
    assert response.text == (
        "biller_code,biller_transaction_id,reference,amount,status,paid_at\n"
        "ELECTROCO,EC-TX-000001,settled,350.00,PAID,2026-12-10T09:30:00Z\n"
    )


def test_request_log_extracts_reference_from_payment_body_and_status_path(
    electroco_app: ElectroCoFixture,
) -> None:
    client, state, _, _ = electroco_app
    _pay(client, "logged-reference")
    client.get("/api/v1/payments/logged-reference")
    assert state.request_log[0].reference == "logged-reference"
    assert state.request_log[1].reference == "logged-reference"
    assert state.request_log[1].method == "GET"
