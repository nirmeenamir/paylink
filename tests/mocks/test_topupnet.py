import csv
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import StringIO

import pytest
from fastapi.testclient import TestClient
from httpx import Response as ClientResponse

from mocks.common.state import MockState
from mocks.topupnet.app import create_app
from mocks.topupnet.callbacks import CallbackJob
from tests.mocks.conftest import FixedClock

CALLBACK_URL = "http://app:8000/callbacks/topupnet"
TEST_DATE = "2026-12-10"
TopUpNetFixture = tuple[
    TestClient,
    MockState,
    FixedClock,
    list[float],
    "RecordingScheduler",
]


class RecordingScheduler:
    def __init__(self) -> None:
        self.jobs: list[CallbackJob] = []

    def schedule(self, job: CallbackJob) -> None:
        self.jobs.append(job)


@pytest.fixture
def topupnet_app() -> Generator[TopUpNetFixture, None, None]:
    clock = FixedClock(datetime(2026, 12, 10, 9, 30, tzinfo=UTC))
    sleeps: list[float] = []
    scheduler = RecordingScheduler()

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    app = create_app(clock=clock, sleep=fake_sleep, scheduler=scheduler)
    client = TestClient(app)
    try:
        yield client, app.state.mock_state, clock, sleeps, scheduler
    finally:
        client.close()


def _set_behavior(client: TestClient, **behavior: object) -> None:
    response = client.post("/_control/behavior", json=behavior)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def _topup(
    client: TestClient,
    reference: str,
    phone_number: str = "01012345678",
    amount: object = "50.00",
    callback_url: str = CALLBACK_URL,
) -> ClientResponse:
    return client.post(
        "/api/topup",
        json={
            "reference": reference,
            "phone_number": phone_number,
            "amount": amount,
            "callback_url": callback_url,
        },
    )


def test_create_topup_returns_accepted_and_schedules_exact_callback(
    topupnet_app: TopUpNetFixture,
) -> None:
    client, state, clock, _, scheduler = topupnet_app
    response = client.post(
        "/api/topup",
        json={
            "reference": "topup-1",
            "phone_number": "01012345678",
            "amount": "50.00",
            "callback_url": CALLBACK_URL,
            "ignored": "value",
        },
    )
    assert response.status_code == 202
    assert response.json() == {
        "status": "ACCEPTED",
        "reference": "topup-1",
        "topupnet_id": "TN-000001",
    }
    assert len(scheduler.jobs) == 1
    job = scheduler.jobs[0]
    assert job.url == CALLBACK_URL
    assert job.delay_seconds == 3
    assert job.copies == 1
    assert job.payload == {
        "reference": "topup-1",
        "topupnet_id": "TN-000001",
        "status": "SUCCESS",
        "timestamp": (clock() + timedelta(seconds=3)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    payment = state.payments["topup-1"]
    assert payment.amount == Decimal("50.00")
    assert payment.details == {
        "phone_number": "01012345678",
        "callback_url": CALLBACK_URL,
        "callback_result": "success",
    }


@pytest.mark.parametrize(
    "phone_number",
    ["12345", "01312345678", "0101234567", "٠١٠١٢٣٤٥٦٧٨"],
)
def test_invalid_phone_returns_invalid_phone(
    topupnet_app: TopUpNetFixture,
    phone_number: str,
) -> None:
    client, state, _, _, scheduler = topupnet_app
    response = _topup(client, "bad-phone", phone_number=phone_number)
    assert response.status_code == 400
    assert response.json() == {"error_code": "INVALID_PHONE"}
    assert state.payments == {}
    assert scheduler.jobs == []


@pytest.mark.parametrize("prefix", ["010", "011", "012", "015"])
def test_accepted_phone_prefixes(topupnet_app: TopUpNetFixture, prefix: str) -> None:
    client, _, _, _, _ = topupnet_app
    response = _topup(client, f"phone-{prefix}", phone_number=f"{prefix}12345678")
    assert response.status_code == 202


@pytest.mark.parametrize(
    "payload",
    [
        {"reference": "bad-amount", "phone_number": "01012345678", "amount": "0.00"},
        {"reference": "bad-amount", "phone_number": "01012345678", "amount": "-5.00"},
        {"reference": "bad-amount", "phone_number": "01012345678", "amount": "50"},
        {"reference": "bad-amount", "phone_number": "01012345678", "amount": 50.0},
        {
            "reference": "missing-url",
            "phone_number": "01012345678",
            "amount": "50.00",
        },
        {
            "reference": "bad-url",
            "phone_number": "01012345678",
            "amount": "50.00",
            "callback_url": "ftp://x",
        },
        {
            "reference": "x" * 65,
            "phone_number": "01012345678",
            "amount": "50.00",
            "callback_url": CALLBACK_URL,
        },
    ],
)
def test_invalid_topup_fields_return_invalid_request(
    topupnet_app: TopUpNetFixture,
    payload: dict[str, object],
) -> None:
    client, _, _, _, _ = topupnet_app
    response = client.post("/api/topup", json=payload)
    assert response.status_code == 400
    assert response.json() == {"error_code": "INVALID_REQUEST"}


def test_invalid_request_wins_over_invalid_phone(topupnet_app: TopUpNetFixture) -> None:
    client, _, _, _, _ = topupnet_app
    response = client.post(
        "/api/topup",
        json={
            "reference": "invalid-both",
            "phone_number": "12345",
            "amount": "0.00",
            "callback_url": CALLBACK_URL,
        },
    )
    assert response.status_code == 400
    assert response.json() == {"error_code": "INVALID_REQUEST"}


def test_non_json_and_non_object_bodies_are_invalid_requests(
    topupnet_app: TopUpNetFixture,
) -> None:
    client, _, _, _, _ = topupnet_app
    non_json = client.post(
        "/api/topup",
        content="not json",
        headers={"content-type": "application/json"},
    )
    non_object = client.post("/api/topup", json=["not", "an", "object"])
    assert non_json.status_code == non_object.status_code == 400
    assert non_json.json() == non_object.json() == {"error_code": "INVALID_REQUEST"}


def test_reference_of_64_characters_is_accepted(topupnet_app: TopUpNetFixture) -> None:
    client, _, _, _, _ = topupnet_app
    response = _topup(client, "x" * 64)
    assert response.status_code == 202


def test_idempotency_returns_stored_answer_without_new_id_or_callback(
    topupnet_app: TopUpNetFixture,
) -> None:
    client, state, _, _, scheduler = topupnet_app
    first = _topup(client, "same-reference")
    _set_behavior(client, mode="delay")
    duplicate = _topup(client, "same-reference")
    assert first.status_code == duplicate.status_code == 202
    assert duplicate.json() == first.json()
    assert len(state.payments) == 1
    assert len(scheduler.jobs) == 1
    next_topup = _topup(client, "next-reference")
    assert next_topup.json()["topupnet_id"] == "TN-000002"


def test_status_is_pending_until_final_at_then_success(
    topupnet_app: TopUpNetFixture,
) -> None:
    client, _, clock, _, _ = topupnet_app
    _topup(client, "status-success")
    pending = client.get("/api/topup/status-success")
    assert pending.status_code == 200
    assert pending.json() == {
        "status": "PENDING",
        "reference": "status-success",
        "topupnet_id": "TN-000001",
    }
    clock.set(clock() + timedelta(seconds=3))
    success = client.get("/api/topup/status-success")
    assert success.json()["status"] == "SUCCESS"


def test_failed_callback_result_is_failed_and_has_error_code(
    topupnet_app: TopUpNetFixture,
) -> None:
    client, _, clock, _, scheduler = topupnet_app
    _set_behavior(client, mode="normal", callback_result="failed")
    _topup(client, "failed-topup")
    assert scheduler.jobs[0].payload == {
        "reference": "failed-topup",
        "topupnet_id": "TN-000001",
        "status": "FAILED",
        "timestamp": (clock() + timedelta(seconds=3)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "error_code": "OPERATOR_REJECTED",
    }
    clock.set(clock() + timedelta(seconds=3))
    status = client.get("/api/topup/failed-topup")
    assert status.json()["status"] == "FAILED"


def test_unknown_status_is_exact_not_found(topupnet_app: TopUpNetFixture) -> None:
    client, _, _, _, _ = topupnet_app
    response = client.get("/api/topup/unknown")
    assert response.status_code == 404
    assert response.json() == {"status": "NOT_FOUND"}


def test_callback_result_none_still_completes_and_settles(
    topupnet_app: TopUpNetFixture,
) -> None:
    client, _, clock, _, scheduler = topupnet_app
    _set_behavior(client, mode="normal", callback_result="none")
    _topup(client, "no-callback")
    assert scheduler.jobs == []
    assert client.get("/api/topup/no-callback").json()["status"] == "PENDING"
    clock.set(clock() + timedelta(seconds=3))
    assert client.get("/api/topup/no-callback").json()["status"] == "SUCCESS"
    settlement = client.get("/_control/settlement", params={"date": TEST_DATE})
    rows = list(csv.DictReader(StringIO(settlement.text)))
    assert len(rows) == 1
    assert rows[0]["biller_code"] == "TOPUPNET"
    assert rows[0]["biller_transaction_id"] == "TN-000001"
    assert rows[0]["reference"] == "no-callback"
    assert rows[0]["status"] == "PAID"


def test_callback_delay_is_sticky_and_reset_restores_defaults(
    topupnet_app: TopUpNetFixture,
) -> None:
    client, state, clock, _, scheduler = topupnet_app
    _set_behavior(client, mode="normal", callback_delay_seconds=120)
    _topup(client, "long-delay")
    payment = state.payments["long-delay"]
    assert scheduler.jobs[-1].delay_seconds == 120
    assert payment.final_at == clock() + timedelta(seconds=120)
    _topup(client, "also-long")
    assert scheduler.jobs[-1].delay_seconds == 120
    assert state.payments["also-long"].final_at == clock() + timedelta(seconds=120)

    reset = client.post("/_control/reset")
    assert reset.status_code == 200
    assert state.sticky.callback_delay_seconds == 3
    assert state.sticky.callback_result == "success"
    _topup(client, "default-again")
    assert scheduler.jobs[-1].delay_seconds == 3


def test_duplicate_callback_mode_schedules_two_copies(
    topupnet_app: TopUpNetFixture,
) -> None:
    client, _, _, _, scheduler = topupnet_app
    _set_behavior(client, mode="duplicate_callback")
    response = _topup(client, "duplicate")
    assert response.status_code == 202
    assert len(scheduler.jobs) == 1
    assert scheduler.jobs[0].copies == 2


def test_drop_response_records_and_schedules_but_logs_no_response(
    topupnet_app: TopUpNetFixture,
) -> None:
    client, state, _, sleeps, scheduler = topupnet_app
    _set_behavior(client, mode="drop_response")
    response = _topup(client, "dropped-response")
    assert response.status_code == 504
    assert response.content == b""
    assert sleeps == [30]
    assert state.request_log[-1].response_status is None
    assert "dropped-response" in state.payments
    assert len(scheduler.jobs) == 1


def test_drop_response_with_no_callback_does_not_schedule(
    topupnet_app: TopUpNetFixture,
) -> None:
    client, state, _, _, scheduler = topupnet_app
    _set_behavior(client, mode="drop_response", callback_result="none")
    response = _topup(client, "dropped-no-callback")
    assert response.status_code == 504
    assert "dropped-no-callback" in state.payments
    assert scheduler.jobs == []


def test_drop_request_does_not_record_or_schedule(
    topupnet_app: TopUpNetFixture,
) -> None:
    client, state, _, sleeps, scheduler = topupnet_app
    _set_behavior(client, mode="drop_request")
    response = _topup(client, "not-received")
    assert response.status_code == 504
    assert response.content == b""
    assert sleeps == [30]
    assert "not-received" not in state.payments
    assert scheduler.jobs == []
    assert state.request_log[-1].response_status is None
    missing = client.get("/api/topup/not-received")
    assert missing.status_code == 404
    assert missing.json() == {"status": "NOT_FOUND"}


@pytest.mark.parametrize(
    ("custom_error", "expected"),
    [(None, "OPERATOR_REJECTED"), ("CUSTOM_REJECT", "CUSTOM_REJECT")],
)
def test_refuse_does_not_record_or_schedule(
    topupnet_app: TopUpNetFixture,
    custom_error: str | None,
    expected: str,
) -> None:
    client, state, _, _, scheduler = topupnet_app
    behavior: dict[str, object] = {"mode": "refuse"}
    if custom_error is not None:
        behavior["error_code"] = custom_error
    _set_behavior(client, **behavior)
    response = _topup(client, f"refused-{expected}")
    assert response.status_code == 400
    assert response.json() == {"error_code": expected}
    assert state.payments == {}
    assert scheduler.jobs == []
    assert client.get(f"/api/topup/refused-{expected}").json() == {
        "status": "NOT_FOUND"
    }


def test_delay_records_and_schedules_before_wait(
    topupnet_app: TopUpNetFixture,
) -> None:
    _, _, clock, sleeps, _ = topupnet_app
    scheduler = RecordingScheduler()
    state_holder: list[MockState] = []
    state_at_wait: list[tuple[int, int]] = []

    async def observing_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        state = state_holder[0]
        state_at_wait.append((len(state.payments), len(scheduler.jobs)))

    app = create_app(clock=clock, sleep=observing_sleep, scheduler=scheduler)
    state_holder.append(app.state.mock_state)
    with TestClient(app) as client:
        _set_behavior(client, mode="delay", delay_seconds=12)
        response = _topup(client, "delayed")
    assert response.status_code == 202
    assert response.json()["topupnet_id"] == "TN-000001"
    assert sleeps[-1] == 12
    assert state_at_wait == [(1, 1)]


def test_delay_only_delays_status_when_applies_to_all(
    topupnet_app: TopUpNetFixture,
) -> None:
    client, _, _, sleeps, _ = topupnet_app
    _set_behavior(client, mode="delay", delay_seconds=5)
    _topup(client, "delayed-status")
    assert client.get("/api/topup/delayed-status").status_code == 200
    assert sleeps == [5]
    _set_behavior(client, mode="delay", delay_seconds=7, applies_to="all")
    client.get("/api/topup/delayed-status")
    assert sleeps == [5, 7]


def test_down_affects_create_and_status_but_not_health(
    topupnet_app: TopUpNetFixture,
) -> None:
    client, _, _, _, _ = topupnet_app
    _set_behavior(client, mode="down")
    create = _topup(client, "down-create")
    status = client.get("/api/topup/down-status")
    assert create.status_code == status.status_code == 503
    assert create.json() == status.json() == {"error_code": "SERVICE_UNAVAILABLE"}
    assert client.get("/health").status_code == 200


def test_settlement_excludes_failed_and_pending_topups(
    topupnet_app: TopUpNetFixture,
) -> None:
    client, _, clock, _, _ = topupnet_app
    _set_behavior(client, mode="normal", callback_result="failed")
    _topup(client, "failed-settlement")
    clock.set(clock() + timedelta(seconds=3))
    _set_behavior(client, mode="normal", callback_result="success")
    _topup(client, "pending-settlement")
    settlement = client.get("/_control/settlement", params={"date": TEST_DATE})
    rows = list(csv.DictReader(StringIO(settlement.text)))
    assert rows == []


def test_request_log_extracts_reference_from_body_and_status_path(
    topupnet_app: TopUpNetFixture,
) -> None:
    client, state, _, _, _ = topupnet_app
    _topup(client, "logged-reference")
    client.get("/api/topup/logged-reference")
    assert state.request_log[0].reference == "logged-reference"
    assert state.request_log[1].reference == "logged-reference"
    assert state.request_log[1].method == "GET"
