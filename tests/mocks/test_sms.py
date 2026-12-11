from collections.abc import Generator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from mocks.sms.app import SmsState, create_app
from tests.mocks.conftest import FixedClock

SmsFixture = tuple[TestClient, SmsState, FixedClock, list[float], list[int]]
_MESSAGE = {
    "to": "01012345678",
    "message": "Your payment of 350.00 EGP was completed.",
    "reference": "PL-20261210-000123",
}
_RECEIVED_AT = "2026-12-10T09:30:00Z"


@pytest.fixture
def sms_app() -> Generator[SmsFixture, None, None]:
    clock = FixedClock(datetime(2026, 12, 10, 9, 30, tzinfo=UTC))
    sleeps: list[float] = []
    message_counts_at_sleep: list[int] = []
    state: SmsState | None = None

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        assert state is not None
        message_counts_at_sleep.append(len(state.messages))

    app = create_app(clock=clock, sleep=fake_sleep)
    state = app.state.mock_state
    client = TestClient(app)
    try:
        yield client, state, clock, sleeps, message_counts_at_sleep
    finally:
        client.close()


def _set_behavior(client: TestClient, **behavior: object) -> None:
    response = client.post("/_control/behavior", json=behavior)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_send_returns_exact_answer_and_lists_message(sms_app: SmsFixture) -> None:
    client, _, _, _, _ = sms_app
    response = client.post("/sms/send", json=_MESSAGE)
    assert response.status_code == 200
    assert response.json() == {"status": "SENT", "message_id": "SMS-000001"}
    assert client.get("/sms/messages").json() == [
        {
            "message_id": "SMS-000001",
            "to": "01012345678",
            "message": "Your payment of 350.00 EGP was completed.",
            "reference": "PL-20261210-000123",
            "received_at": _RECEIVED_AT,
        }
    ]


def test_every_send_has_a_new_id_even_for_repeated_reference(sms_app: SmsFixture) -> None:
    client, _, _, _, _ = sms_app
    first = client.post("/sms/send", json=_MESSAGE)
    second = client.post("/sms/send", json=_MESSAGE)
    assert first.json() == {"status": "SENT", "message_id": "SMS-000001"}
    assert second.json() == {"status": "SENT", "message_id": "SMS-000002"}
    messages = client.get("/sms/messages").json()
    assert [message["message_id"] for message in messages] == ["SMS-000001", "SMS-000002"]


@pytest.mark.parametrize("reference", [pytest.param(..., id="absent"), None])
def test_reference_may_be_absent_or_null(
    sms_app: SmsFixture,
    reference: object,
) -> None:
    client, _, _, _, _ = sms_app
    payload: dict[str, object] = {key: value for key, value in _MESSAGE.items() if key != "reference"}
    if reference is not ...:
        payload["reference"] = reference
    response = client.post("/sms/send", json=payload)
    assert response.status_code == 200
    assert client.get("/sms/messages").json()[0]["reference"] is None


@pytest.mark.parametrize(
    "content",
    [
        "not json",
    ],
)
def test_send_rejects_non_json_body(sms_app: SmsFixture, content: str) -> None:
    client, _, _, _, _ = sms_app
    response = client.post(
        "/sms/send",
        content=content,
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json() == {"error_code": "INVALID_REQUEST"}


@pytest.mark.parametrize(
    "payload",
    [
        ["not", "an", "object"],
        {"message": "message", "reference": "ref"},
        {"to": "", "message": "message"},
        {"to": "01012345678"},
        {"to": "01012345678", "message": ""},
        {"to": 123, "message": "message"},
        {"to": "01012345678", "message": "message", "reference": "x" * 65},
    ],
)
def test_send_rejects_invalid_fields(sms_app: SmsFixture, payload: object) -> None:
    client, state, _, _, _ = sms_app
    response = client.post("/sms/send", json=payload)
    assert response.status_code == 400
    assert response.json() == {"error_code": "INVALID_REQUEST"}
    assert state.messages == []


def test_send_accepts_64_character_reference(sms_app: SmsFixture) -> None:
    client, _, _, _, _ = sms_app
    response = client.post("/sms/send", json={**_MESSAGE, "reference": "x" * 64})
    assert response.status_code == 200
    assert client.get("/sms/messages").json()[0]["reference"] == "x" * 64


def test_down_rejects_send_but_inspection_and_health_work(sms_app: SmsFixture) -> None:
    client, state, _, _, _ = sms_app
    _set_behavior(client, mode="down")
    response = client.post("/sms/send", json=_MESSAGE)
    assert response.status_code == 503
    assert response.json() == {"error_code": "SERVICE_UNAVAILABLE"}
    assert state.messages == []
    assert client.get("/sms/messages").status_code == 200
    assert client.get("/health").status_code == 200


def test_down_retries_are_logged_for_hard_case_5(sms_app: SmsFixture) -> None:
    client, state, _, _, _ = sms_app
    _set_behavior(client, mode="down")
    for _ in range(4):
        response = client.post("/sms/send", json=_MESSAGE)
        assert response.status_code == 503
    entries = client.get("/_control/requests").json()
    assert len(entries) == 4
    assert all(
        entry["method"] == "POST"
        and entry["path"] == "/sms/send"
        and entry["reference"] == "PL-20261210-000123"
        and entry["response_status"] == 503
        for entry in entries
    )
    assert state.messages == []


def test_message_inspection_is_excluded_from_request_log(sms_app: SmsFixture) -> None:
    client, state, _, _, _ = sms_app
    client.post("/sms/send", json=_MESSAGE)
    client.get("/sms/messages")
    entries = client.get("/_control/requests").json()
    assert len(entries) == 1
    assert entries[0]["method"] == "POST"
    assert entries[0]["path"] == "/sms/send"
    assert entries[0]["reference"] == "PL-20261210-000123"
    assert len(state.request_log) == 1


@pytest.mark.parametrize("delay_seconds", [12, 4])
def test_delay_accepts_before_sleep_and_uses_configured_delay(
    sms_app: SmsFixture,
    delay_seconds: int,
) -> None:
    client, _, _, sleeps, message_counts_at_sleep = sms_app
    behavior: dict[str, object] = {"mode": "delay"}
    if delay_seconds != 12:
        behavior["delay_seconds"] = delay_seconds
    _set_behavior(client, **behavior)
    response = client.post("/sms/send", json=_MESSAGE)
    assert response.status_code == 200
    assert response.json() == {"status": "SENT", "message_id": "SMS-000001"}
    assert sleeps == [delay_seconds]
    assert message_counts_at_sleep == [1]


def test_delay_applies_to_send_but_not_message_inspection(sms_app: SmsFixture) -> None:
    client, _, _, sleeps, _ = sms_app
    _set_behavior(client, mode="delay", delay_seconds=7, applies_to="all")
    client.get("/sms/messages")
    assert sleeps == []
    assert client.post("/sms/send", json=_MESSAGE).status_code == 200
    assert sleeps == [7]


@pytest.mark.parametrize(
    "mode",
    ["refuse", "drop_response", "drop_request", "duplicate_callback"],
)
def test_unsupported_modes_are_rejected(sms_app: SmsFixture, mode: str) -> None:
    client, _, _, _, _ = sms_app
    response = client.post("/_control/behavior", json={"mode": mode})
    assert response.status_code == 400


def test_reset_clears_messages_and_logs_but_keeps_id_counter(
    sms_app: SmsFixture,
) -> None:
    client, state, _, _, _ = sms_app
    client.post("/sms/send", json=_MESSAGE)
    client.post("/sms/send", json=_MESSAGE)
    assert len(state.request_log) == 2
    reset = client.post("/_control/reset")
    assert reset.status_code == 200
    assert state.messages == []
    assert state.request_log == []
    next_message = client.post("/sms/send", json=_MESSAGE)
    assert next_message.json() == {"status": "SENT", "message_id": "SMS-000003"}


def test_settlement_endpoint_is_not_available(sms_app: SmsFixture) -> None:
    client, _, _, _, _ = sms_app
    assert client.get("/_control/settlement").status_code == 404

