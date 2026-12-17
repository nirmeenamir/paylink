import hashlib
import hmac
import json
from collections.abc import Generator
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from mocks.common.state import MockState
from mocks.electroco.app import create_app
from tests.mocks.conftest import FixedClock

SECRET = "electroco-v2-test-secret"
TEST_DATE = "2026-12-10"
ElectroCoV2Fixture = tuple[TestClient, MockState, FixedClock, list[float]]


@pytest.fixture
def electroco_v2_app(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[ElectroCoV2Fixture, None, None]:
    clock = FixedClock(datetime(2026, 12, 10, 9, 30, tzinfo=UTC))
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setenv("ELECTROCO_V2_SECRET", SECRET)
    monkeypatch.setenv("ELECTROCO_V2_CHECK_TIMESTAMP", "true")
    app = create_app(clock=clock, sleep=fake_sleep)
    client = TestClient(app)
    try:
        yield client, app.state.mock_state, clock, sleeps
    finally:
        client.close()


def _signature(timestamp: str, body: bytes, secret: str = SECRET) -> str:
    return hmac.new(
        secret.encode(),
        f"{timestamp}.".encode() + body,
        hashlib.sha256,
    ).hexdigest()


def _headers(
    clock: FixedClock,
    body: bytes,
    *,
    secret: str = SECRET,
    timestamp: str | None = None,
    signed_timestamp: str | None = None,
) -> dict[str, str]:
    header_timestamp = timestamp or str(int(clock().timestamp()))
    timestamp_to_sign = signed_timestamp or header_timestamp
    return {
        "content-type": "application/json",
        "X-Timestamp": header_timestamp,
        "X-Signature": _signature(timestamp_to_sign, body, secret),
    }


def _v2_request(
    client: TestClient,
    clock: FixedClock,
    method: str,
    path: str,
    *,
    body: bytes = b"",
    headers: dict[str, str] | None = None,
    signed_body: bytes | None = None,
) -> Response:
    request_headers = headers or _headers(
        clock,
        body if signed_body is None else signed_body,
    )
    return client.request(method, path, content=body, headers=request_headers)


def _v2_post(
    client: TestClient,
    clock: FixedClock,
    path: str,
    payload: object,
) -> Response:
    body = json.dumps(payload, separators=(",", ":")).encode()
    return _v2_request(client, clock, "POST", path, body=body)


def _v2_payment(
    client: TestClient,
    clock: FixedClock,
    merchant_ref: str,
    meter_no: str = "10000001",
    amount_piasters: object = 35000,
) -> Response:
    return _v2_post(
        client,
        clock,
        "/api/v2/payments",
        {
            "merchant_ref": merchant_ref,
            "meter_no": meter_no,
            "amount_piasters": amount_piasters,
        },
    )


def _v2_status(
    client: TestClient,
    clock: FixedClock,
    merchant_ref: str,
) -> Response:
    return _v2_request(
        client,
        clock,
        "GET",
        f"/api/v2/payments/{merchant_ref}",
    )


def _set_behavior(client: TestClient, **behavior: object) -> None:
    response = client.post("/_control/behavior", json=behavior)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_v2_inquiry_converts_due_amount_and_validates_body(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, _, clock, _ = electroco_v2_app
    inquiry = _v2_post(
        client,
        clock,
        "/api/v2/bills/inquiry",
        {"meter_no": "10000001"},
    )
    assert inquiry.status_code == 200
    assert inquiry.json() == {
        "meter_no": "10000001",
        "customer_name": "Test Customer One",
        "bill_id": "EC-BILL-0001",
        "amount_due_piasters": 35000,
        "currency": "EGP",
    }

    unknown = _v2_post(
        client,
        clock,
        "/api/v2/bills/inquiry",
        {"meter_no": "99999999"},
    )
    invalid = _v2_post(client, clock, "/api/v2/bills/inquiry", {})
    assert unknown.status_code == 404
    assert unknown.json() == {"error": "METER_NOT_FOUND"}
    assert invalid.status_code == 400
    assert invalid.json() == {"error": "INVALID_REQUEST"}


def test_v2_rejects_malformed_payment_body_and_unknown_meter(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, _, clock, _ = electroco_v2_app
    malformed_body = b"not json"
    malformed = _v2_request(
        client,
        clock,
        "POST",
        "/api/v2/payments",
        body=malformed_body,
    )
    unknown_meter = _v2_payment(
        client,
        clock,
        "unknown-meter-v2",
        meter_no="99999999",
    )
    assert malformed.status_code == 400
    assert malformed.json() == {"error": "INVALID_REQUEST"}
    assert unknown_meter.status_code == 404
    assert unknown_meter.json() == {"error": "METER_NOT_FOUND"}


@pytest.mark.parametrize(
    "merchant_ref",
    ["", "x" * 65, 123, True],
)
def test_v2_rejects_invalid_merchant_reference(
    electroco_v2_app: ElectroCoV2Fixture,
    merchant_ref: object,
) -> None:
    client, _, clock, _ = electroco_v2_app
    response = _v2_post(
        client,
        clock,
        "/api/v2/payments",
        {
            "merchant_ref": merchant_ref,
            "meter_no": "10000001",
            "amount_piasters": 35000,
        },
    )
    assert response.status_code == 400
    assert response.json() == {"error": "INVALID_REQUEST"}


def test_v2_accepts_64_character_merchant_reference(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, _, clock, _ = electroco_v2_app
    reference = "x" * 64
    response = _v2_payment(client, clock, reference)
    assert response.status_code == 200
    assert response.json()["merchant_ref"] == reference


def test_v2_payments_map_paid_refused_and_fixture_refusals(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, state, clock, _ = electroco_v2_app
    paid = _v2_payment(client, clock, "paid-v2")
    mismatch = _v2_payment(client, clock, "mismatch-v2", amount_piasters=35001)
    suspended = _v2_payment(
        client,
        clock,
        "suspended-v2",
        meter_no="10000003",
        amount_piasters=20000,
    )
    already_paid = _v2_payment(
        client,
        clock,
        "already-paid-v2",
        meter_no="10000010",
        amount_piasters=15000,
    )

    assert paid.json() == {
        "result": "PAID",
        "merchant_ref": "paid-v2",
        "tx_id": "EC-TX-000001",
    }
    assert mismatch.json() == {
        "result": "REFUSED",
        "merchant_ref": "mismatch-v2",
        "error": "AMOUNT_MISMATCH",
    }
    assert suspended.json()["error"] == "METER_SUSPENDED"
    assert already_paid.json()["error"] == "BILL_ALREADY_PAID"
    assert len(state.payments) == 4
    assert state.payments["paid-v2"].amount == Decimal("350.00")


@pytest.mark.parametrize("amount", [35000.0, True, "35000", -1])
def test_v2_rejects_non_integer_or_negative_piasters(
    electroco_v2_app: ElectroCoV2Fixture,
    amount: object,
) -> None:
    client, state, clock, _ = electroco_v2_app
    response = _v2_payment(client, clock, "invalid-piasters", amount_piasters=amount)
    assert response.status_code == 400
    assert response.json() == {"error": "INVALID_REQUEST"}
    assert "invalid-piasters" not in state.payments


def test_v2_zero_piasters_is_a_business_refusal(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, state, clock, _ = electroco_v2_app
    response = _v2_payment(client, clock, "zero-v2", amount_piasters=0)
    assert response.status_code == 200
    assert response.json() == {
        "result": "REFUSED",
        "merchant_ref": "zero-v2",
        "error": "AMOUNT_MISMATCH",
    }
    assert state.payments["zero-v2"].amount == Decimal("0.00")


def test_v2_requires_signature_over_exact_raw_body(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, _, clock, _ = electroco_v2_app
    body_a = (
        b'{"merchant_ref":"tampered","meter_no":"10000001",'
        b'"amount_piasters":35000}'
    )
    body_b = (
        b'{"merchant_ref":"tampered","meter_no":"10000001",'
        b'"amount_piasters":35001}'
    )
    valid = _v2_request(
        client,
        clock,
        "POST",
        "/api/v2/payments",
        body=body_a,
    )
    missing = client.post(
        "/api/v2/payments",
        content=body_a,
        headers={"X-Timestamp": str(int(clock().timestamp()))},
    )
    wrong_secret = _v2_request(
        client,
        clock,
        "POST",
        "/api/v2/payments",
        body=body_a,
        headers=_headers(clock, body_a, secret="wrong-secret"),
    )
    tampered = _v2_request(
        client,
        clock,
        "POST",
        "/api/v2/payments",
        body=body_b,
        signed_body=body_a,
    )
    wrong_signed_timestamp = _v2_request(
        client,
        clock,
        "POST",
        "/api/v2/payments",
        body=body_a,
        headers=_headers(
            clock,
            body_a,
            signed_timestamp=str(int(clock().timestamp()) - 1),
        ),
    )

    assert valid.status_code == 200
    for rejected in (missing, wrong_secret, tampered, wrong_signed_timestamp):
        assert rejected.status_code == 401
        assert rejected.json() == {"error": "INVALID_SIGNATURE"}


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/v2/bills/inquiry", b'{"meter_no":"10000001"}'),
        (
            "POST",
            "/api/v2/payments",
            b'{"merchant_ref":"no-headers","meter_no":"10000001",'
            b'"amount_piasters":35000}',
        ),
        ("GET", "/api/v2/payments/no-headers", b""),
    ],
)
def test_v2_every_route_rejects_missing_signature_headers(
    electroco_v2_app: ElectroCoV2Fixture,
    method: str,
    path: str,
    body: bytes,
) -> None:
    client, _, _, _ = electroco_v2_app
    response = client.request(method, path, content=body, headers={})
    assert response.status_code == 401
    assert response.json() == {"error": "INVALID_SIGNATURE"}


def test_v2_get_status_rejects_a_signature_over_nonempty_body(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, _, clock, _ = electroco_v2_app
    body = b"{}"
    response = _v2_request(
        client,
        clock,
        "GET",
        "/api/v2/payments/nonempty-get-body",
        body=body,
        headers=_headers(clock, body),
    )
    assert response.status_code == 401
    assert response.json() == {"error": "INVALID_SIGNATURE"}


def test_v2_correct_signature_in_uppercase_is_rejected(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, _, clock, _ = electroco_v2_app
    body = b'{"meter_no":"10000001"}'
    headers = _headers(clock, body)
    headers["X-Signature"] = headers["X-Signature"].upper()
    response = _v2_request(
        client,
        clock,
        "POST",
        "/api/v2/bills/inquiry",
        body=body,
        headers=headers,
    )
    assert response.status_code == 401
    assert response.json() == {"error": "INVALID_SIGNATURE"}


def test_v2_wrong_signature_is_rejected_before_expired_timestamp(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, _, clock, _ = electroco_v2_app
    body = b'{"meter_no":"10000001"}'
    expired_timestamp = str(int(clock().timestamp()) - 301)
    response = _v2_request(
        client,
        clock,
        "POST",
        "/api/v2/bills/inquiry",
        body=body,
        headers={
            "content-type": "application/json",
            "X-Timestamp": expired_timestamp,
            "X-Signature": "f" * 64,
        },
    )
    assert response.status_code == 401
    assert response.json() == {"error": "INVALID_SIGNATURE"}


@pytest.mark.parametrize("offset_seconds", [-301, 301])
def test_v2_timestamp_uses_injected_clock(
    electroco_v2_app: ElectroCoV2Fixture,
    offset_seconds: int,
) -> None:
    client, _, clock, _ = electroco_v2_app
    body = b'{"meter_no":"10000001"}'
    expired_timestamp = str(int(clock().timestamp()) + offset_seconds)
    expired_headers = {
        "content-type": "application/json",
        "X-Timestamp": expired_timestamp,
        "X-Signature": _signature(expired_timestamp, body),
    }
    expired = _v2_request(
        client,
        clock,
        "POST",
        "/api/v2/bills/inquiry",
        body=body,
        headers=expired_headers,
    )
    assert expired.status_code == 401
    assert expired.json() == {"error": "TIMESTAMP_EXPIRED"}


@pytest.mark.parametrize("offset_seconds", [-300, 300])
def test_v2_timestamp_boundary_is_inclusive(
    electroco_v2_app: ElectroCoV2Fixture,
    offset_seconds: int,
) -> None:
    client, _, clock, _ = electroco_v2_app
    body = b'{"meter_no":"10000001"}'
    boundary_timestamp = str(int(clock().timestamp()) + offset_seconds)
    response = _v2_request(
        client,
        clock,
        "POST",
        "/api/v2/bills/inquiry",
        body=body,
        headers=_headers(clock, body, timestamp=boundary_timestamp),
    )
    assert response.status_code == 200


def test_v2_timestamp_check_can_be_disabled_without_disabling_signature(
    electroco_v2_app: ElectroCoV2Fixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _, clock, _ = electroco_v2_app
    monkeypatch.setenv("ELECTROCO_V2_CHECK_TIMESTAMP", "false")
    body = b'{"meter_no":"10000001"}'
    expired_timestamp = "1"
    expired_headers = {
        "content-type": "application/json",
        "X-Timestamp": expired_timestamp,
        "X-Signature": _signature(expired_timestamp, body),
    }
    app = create_app(clock=clock)
    with TestClient(app) as env_client:
        accepted = _v2_request(
            env_client,
            clock,
            "POST",
            "/api/v2/bills/inquiry",
            body=body,
            headers=expired_headers,
        )
        bad_signature = _v2_request(
            env_client,
            clock,
            "POST",
            "/api/v2/bills/inquiry",
            body=body,
            headers={**expired_headers, "X-Signature": "a" * 64},
        )
    assert accepted.status_code == 200
    assert bad_signature.status_code == 401
    assert bad_signature.json() == {"error": "INVALID_SIGNATURE"}


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Timestamp": "not-a-number", "X-Signature": "0" * 64},
        {"X-Timestamp": "1", "X-Signature": "A" * 64},
        {"X-Timestamp": "1", "X-Signature": "not-hex"},
    ],
)
def test_v2_malformed_signature_headers_are_invalid_signature(
    electroco_v2_app: ElectroCoV2Fixture,
    headers: dict[str, str],
) -> None:
    client, _, clock, _ = electroco_v2_app
    response = client.post(
        "/api/v2/bills/inquiry",
        content=b'{"meter_no":"10000001"}',
        headers=headers,
    )
    assert response.status_code == 401
    assert response.json() == {"error": "INVALID_SIGNATURE"}


def test_v2_status_signature_uses_empty_body(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, _, clock, _ = electroco_v2_app
    response = _v2_status(client, clock, "never-seen")
    assert response.status_code == 404
    assert response.json() == {
        "result": "NOT_FOUND",
        "merchant_ref": "never-seen",
    }


def test_v2_idempotency_shares_records_with_v1(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, state, clock, _ = electroco_v2_app
    first = _v2_payment(client, clock, "shared-reference")
    duplicate = _v2_payment(client, clock, "shared-reference")
    via_v1 = client.post(
        "/api/v1/payments",
        json={
            "reference": "shared-v1-v2",
            "meter_number": "10000001",
            "amount": "350.00",
        },
    )
    via_v2 = _v2_payment(client, clock, "shared-v1-v2")
    v2_status = _v2_status(client, clock, "shared-v1-v2")

    assert duplicate.json() == first.json()
    assert first.json()["tx_id"] == "EC-TX-000001"
    assert via_v1.json()["biller_transaction_id"] == "EC-TX-000002"
    assert via_v2.json()["tx_id"] == "EC-TX-000002"
    assert v2_status.json() == via_v2.json()
    assert len(state.payments) == 2


def test_v2_created_payment_is_idempotent_when_retried_via_v1(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, state, clock, _ = electroco_v2_app
    via_v2 = _v2_payment(client, clock, "v2-then-v1")
    via_v1 = client.post(
        "/api/v1/payments",
        json={
            "reference": "v2-then-v1",
            "meter_number": "10000001",
            "amount": "350.00",
        },
    )
    assert via_v1.status_code == 200
    assert via_v1.json() == {
        "status": "PAID",
        "reference": "v2-then-v1",
        "biller_transaction_id": via_v2.json()["tx_id"],
    }
    assert len(state.payments) == 1


def test_v2_delay_records_before_sleep_and_status_confirms_paid(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, state, clock, sleeps = electroco_v2_app
    _set_behavior(client, mode="delay", delay_seconds=12)
    response = _v2_payment(client, clock, "delayed-v2")
    assert response.status_code == 200
    assert sleeps == [12]
    assert state.payments["delayed-v2"].final_result == "PAID"
    assert _v2_status(client, clock, "delayed-v2").json()["result"] == "PAID"
    assert sleeps == [12]


@pytest.mark.parametrize(
    ("recorded_result", "expected"),
    [
        ("paid", {"result": "PAID", "merchant_ref": "dropped-v2", "tx_id": "EC-TX-000001"}),
        (
            "refused",
            {
                "result": "REFUSED",
                "merchant_ref": "dropped-v2",
                "error": "METER_SUSPENDED",
            },
        ),
    ],
)
def test_v2_drop_response_records_the_configured_result(
    electroco_v2_app: ElectroCoV2Fixture,
    recorded_result: str,
    expected: dict[str, str],
) -> None:
    client, state, clock, sleeps = electroco_v2_app
    _set_behavior(client, mode="drop_response", recorded_result=recorded_result)
    response = _v2_payment(client, clock, "dropped-v2")
    assert response.status_code == 504
    assert response.content == b""
    assert sleeps == [30]
    assert state.request_log[-1].response_status is None
    assert _v2_status(client, clock, "dropped-v2").json() == expected


def test_v2_drop_request_is_not_recorded_and_status_is_not_found(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, state, clock, sleeps = electroco_v2_app
    _set_behavior(client, mode="drop_request")
    response = _v2_payment(client, clock, "not-received-v2")
    status = _v2_status(client, clock, "not-received-v2")
    assert response.status_code == 504
    assert response.content == b""
    assert sleeps == [30]
    assert "not-received-v2" not in state.payments
    assert status.status_code == 404
    assert status.json() == {
        "result": "NOT_FOUND",
        "merchant_ref": "not-received-v2",
    }


def test_v2_refuse_mode_supports_default_and_custom_errors(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, _, clock, sleeps = electroco_v2_app
    _set_behavior(client, mode="refuse")
    default = _v2_payment(client, clock, "default-refusal")
    _set_behavior(client, mode="refuse", error_code="CUSTOM_REFUSAL")
    custom = _v2_payment(client, clock, "custom-refusal")
    assert default.json()["error"] == "METER_SUSPENDED"
    assert custom.json()["error"] == "CUSTOM_REFUSAL"
    assert _v2_post(
        client,
        clock,
        "/api/v2/bills/inquiry",
        {"meter_no": "10000001"},
    ).status_code == 200
    assert _v2_status(client, clock, "unknown-refusal").status_code == 404
    assert sleeps == []


def test_v2_delay_and_refuse_only_affect_all_operations_when_configured(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, _, clock, sleeps = electroco_v2_app
    _set_behavior(client, mode="delay")
    _v2_post(client, clock, "/api/v2/bills/inquiry", {"meter_no": "10000001"})
    _v2_status(client, clock, "unknown-delay")
    assert sleeps == []

    _set_behavior(client, mode="delay", delay_seconds=5, applies_to="all")
    _v2_post(client, clock, "/api/v2/bills/inquiry", {"meter_no": "10000001"})
    _v2_status(client, clock, "unknown-delay-all")
    assert sleeps == [5, 5]

    _set_behavior(client, mode="refuse")
    _v2_post(client, clock, "/api/v2/bills/inquiry", {"meter_no": "10000001"})
    _v2_status(client, clock, "unknown-refuse")
    assert sleeps == [5, 5]


def test_v2_down_precedes_signature_and_affects_status_too(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, _, clock, _ = electroco_v2_app
    _set_behavior(client, mode="down")
    bad_signature = {"X-Timestamp": "malformed", "X-Signature": "bad"}
    inquiry = client.post(
        "/api/v2/bills/inquiry",
        content=b"not json",
        headers=bad_signature,
    )
    status = client.get("/api/v2/payments/down-v2", headers=bad_signature)
    assert inquiry.status_code == status.status_code == 503
    assert inquiry.json() == status.json() == {"error": "SERVICE_UNAVAILABLE"}
    assert client.get("/health").status_code == 200
    assert client.get("/_control/requests").status_code == 200


def test_v2_down_precedes_bad_signature_for_payment_without_recording(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, state, _, _ = electroco_v2_app
    _set_behavior(client, mode="down")
    response = client.post(
        "/api/v2/payments",
        content=(
            b'{"merchant_ref":"down-v2","meter_no":"10000001",'
            b'"amount_piasters":35000}'
        ),
        headers={"X-Timestamp": "malformed", "X-Signature": "bad"},
    )
    assert response.status_code == 503
    assert response.json() == {"error": "SERVICE_UNAVAILABLE"}
    assert "down-v2" not in state.payments


def test_v2_rejected_requests_are_logged_with_merchant_ref(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, state, clock, _ = electroco_v2_app
    body = (
        b'{"merchant_ref":"logged-unauthorized","meter_no":"10000001",'
        b'"amount_piasters":35000}'
    )
    response = client.post(
        "/api/v2/payments",
        content=body,
        headers={"X-Timestamp": str(int(clock().timestamp()))},
    )
    entry = state.request_log[-1]
    assert response.status_code == 401
    assert entry.path == "/api/v2/payments"
    assert entry.body == json.loads(body)
    assert entry.reference == "logged-unauthorized"
    assert entry.response_status == 401


def test_v2_request_log_extracts_reference_from_status_path(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, state, clock, _ = electroco_v2_app
    _v2_status(client, clock, "logged-status-ref")
    assert state.request_log[-1].reference == "logged-status-ref"


def test_v2_settlement_keeps_decimal_pounds(
    electroco_v2_app: ElectroCoV2Fixture,
) -> None:
    client, _, clock, _ = electroco_v2_app
    _v2_payment(client, clock, "settled-v2")
    response = client.get("/_control/settlement", params={"date": TEST_DATE})
    assert response.status_code == 200
    assert response.text == (
        "biller_code,biller_transaction_id,reference,amount,status,paid_at\n"
        "ELECTROCO,EC-TX-000001,settled-v2,350.00,PAID,2026-12-10T09:30:00Z\n"
    )


@pytest.mark.parametrize(
    ("secret", "expected_status"),
    [("secret-b", 200), ("secret-a", 401)],
)
def test_v2_factory_secret_kwarg_overrides_environment(
    electroco_v2_app: ElectroCoV2Fixture,
    monkeypatch: pytest.MonkeyPatch,
    secret: str,
    expected_status: int,
) -> None:
    _, _, clock, _ = electroco_v2_app
    monkeypatch.setenv("ELECTROCO_V2_SECRET", "secret-a")
    app = create_app(clock=clock, v2_secret="secret-b")
    with TestClient(app) as client:
        body = b'{"meter_no":"10000001"}'
        response = _v2_request(
            client,
            clock,
            "POST",
            "/api/v2/bills/inquiry",
            body=body,
            headers=_headers(clock, body, secret=secret),
        )
    assert response.status_code == expected_status


@pytest.mark.parametrize(
    "payload",
    [
        {"merchant_ref": "missing-amount", "meter_no": "10000001"},
        {
            "merchant_ref": "null-amount",
            "meter_no": "10000001",
            "amount_piasters": None,
        },
        {
            "merchant_ref": "invalid-meter-type",
            "meter_no": 10000001,
            "amount_piasters": 35000,
        },
    ],
)
def test_v2_payment_rejects_missing_or_invalid_amount_and_meter(
    electroco_v2_app: ElectroCoV2Fixture,
    payload: dict[str, object],
) -> None:
    client, _, clock, _ = electroco_v2_app
    response = _v2_post(client, clock, "/api/v2/payments", payload)
    assert response.status_code == 400
    assert response.json() == {"error": "INVALID_REQUEST"}
