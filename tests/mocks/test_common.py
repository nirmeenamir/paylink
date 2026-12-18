from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

import mocks.common.money as money
from mocks.common.clock import iso_utc, parse_iso_utc, utc_now
from mocks.common.money import format_pounds, parse_pounds
from mocks.common.settlement import HEADER, build_settlement_csv
from mocks.common.state import (
    BehaviorUpdate,
    MockState,
    Mode,
    RecordedPayment,
    TamperAddLine,
    TamperRule,
)

TEST_DATE = "2026-12-10"
MockApp = tuple[TestClient, MockState, Any]


def _payment(
    reference: str,
    amount: str,
    final_result: str,
    final_at: datetime,
    transaction_id: str | None = None,
) -> RecordedPayment:
    return RecordedPayment(
        reference=reference,
        biller_transaction_id=transaction_id,
        amount=Decimal(amount),
        final_result=final_result,
        error_code=None,
        recorded_at=final_at,
        final_at=final_at,
    )


def test_health_works_when_down_and_health_control_are_not_logged(
    mock_app: MockApp,
) -> None:
    client, state, _ = mock_app
    state.behavior.mode = Mode.down

    assert client.get("/health").status_code == 200
    assert client.get("/_control/requests").json() == []
    assert state.request_log == []


@pytest.mark.parametrize(
    "body,content_type",
    [
        ('{"mode":"normal","unexpected":true}', "application/json"),
        ('{"mode":123}', "application/json"),
        ('{"mode":"delay","delay_seconds":"12"}', "application/json"),
        ("not json", "application/json"),
    ],
)
def test_behavior_rejects_invalid_bodies(
    mock_app: MockApp,
    body: str,
    content_type: str,
) -> None:
    client, _, _ = mock_app
    response = client.post(
        "/_control/behavior",
        content=body,
        headers={"content-type": content_type},
    )
    assert response.status_code == 400
    assert response.json() == {"error_code": "INVALID_REQUEST"}


def test_behavior_rejects_mode_not_supported_by_mock(mock_app: MockApp) -> None:
    client, _, _ = mock_app
    response = client.post(
        "/_control/behavior",
        json={"mode": "duplicate_callback"},
    )
    assert response.status_code == 400
    assert response.json() == {
        "error_code": "INVALID_REQUEST",
        "detail": "mode not supported by this mock",
    }


def test_behavior_non_sticky_values_reset_when_next_update_omits_them(
    mock_app: MockApp,
) -> None:
    client, state, _ = mock_app
    first = client.post(
        "/_control/behavior",
        json={
            "mode": "refuse",
            "delay_seconds": 4,
            "hang_seconds": 6,
            "recorded_result": "refused",
            "error_code": "REJECTED",
            "applies_to": "all",
        },
    )
    assert first.status_code == 200
    second = client.post("/_control/behavior", json={"mode": "down"})
    assert second.status_code == 200
    assert state.behavior.mode is Mode.down
    assert state.behavior.delay_seconds == 12.0
    assert state.behavior.hang_seconds == 30.0
    assert state.behavior.recorded_result == "paid"
    assert state.behavior.error_code is None
    assert state.behavior.applies_to == "payments"


def test_behavior_sticky_settings_survive_omissions_and_accept_null(
    mock_app: MockApp,
) -> None:
    client, state, _ = mock_app
    response = client.post(
        "/_control/behavior",
        json={
            "mode": "normal",
            "normal_delay_seconds": 1.5,
            "callback_delay_seconds": 4,
            "callback_result": "failed",
        },
    )
    assert response.status_code == 200

    response = client.post("/_control/behavior", json={"mode": "down"})
    assert response.status_code == 200
    assert state.sticky.normal_delay_seconds == 1.5
    assert state.sticky.callback_delay_seconds == 4.0
    assert state.sticky.callback_result == "failed"

    response = client.post(
        "/_control/behavior",
        json={
            "mode": "normal",
            "normal_delay_seconds": None,
            "callback_delay_seconds": 0,
            "callback_result": "none",
        },
    )
    assert response.status_code == 200
    assert state.sticky.normal_delay_seconds is None
    assert state.sticky.callback_delay_seconds == 0
    assert state.sticky.callback_result == "none"

    response = client.post("/_control/behavior", json={"mode": "normal"})
    assert response.status_code == 200
    assert state.sticky.normal_delay_seconds is None
    assert state.sticky.callback_delay_seconds == 0
    assert state.sticky.callback_result == "none"


def test_behavior_change_does_not_clear_payments_or_request_log(
    mock_app: MockApp,
) -> None:
    client, state, _ = mock_app
    client.post("/api/pay", json={"reference": "pay-1", "amount": "350.00"})
    original_entry = state.request_log[0]
    state.tamper[date(2026, 12, 10)] = TamperRule()

    response = client.post("/_control/behavior", json={"mode": "down"})
    assert response.status_code == 200
    assert "pay-1" in state.payments
    assert state.request_log == [original_entry]
    assert date(2026, 12, 10) in state.tamper


def test_repeated_reference_is_idempotent(mock_app: MockApp) -> None:
    client, state, _ = mock_app
    first = client.post(
        "/api/pay",
        json={"reference": "pay-1", "amount": "350.00"},
    )
    second = client.post(
        "/api/pay",
        json={"reference": "pay-1", "amount": "350.00"},
    )
    assert first.json() == second.json() == {"status": "PAID"}
    assert len(state.payments) == 1
    assert state.payments["pay-1"].biller_transaction_id == "TEST-TX-000001"


def test_reset_clears_state_but_preserves_id_counters(mock_app: MockApp) -> None:
    client, state, _ = mock_app
    client.post("/api/pay", json={"reference": "pay-1", "amount": "350.00"})
    state.tamper[datetime(2026, 12, 10).date()] = TamperRule()
    state.apply_behavior(
        BehaviorUpdate(
            mode=Mode.normal,
            callback_delay_seconds=7,
            callback_result="failed",
        )
    )
    first_id = state.next_id("OTHER-")

    response = client.post("/_control/reset")
    assert response.status_code == 200
    assert state.payments == {}
    assert state.request_log == []
    assert state.tamper == {}
    assert state.sticky.normal_delay_seconds is None
    assert state.sticky.callback_delay_seconds == 3.0
    assert state.sticky.callback_result == "success"
    assert state.next_id("OTHER-") == "OTHER-000002"
    assert first_id == "OTHER-000001"


def test_request_log_captures_body_and_endpoint_receives_it(mock_app: MockApp) -> None:
    client, state, _ = mock_app
    response = client.post(
        "/api/pay",
        json={"reference": "pay-1", "amount": "350.00"},
    )
    assert response.status_code == 200
    assert state.payments["pay-1"].amount == Decimal("350.00")
    assert state.request_log[0].to_json() == {
        "received_at": "2026-12-10T09:30:00Z",
        "method": "POST",
        "path": "/api/pay",
        "body": {"reference": "pay-1", "amount": "350.00"},
        "reference": "pay-1",
        "response_status": 200,
    }


def test_down_response_is_logged_with_503(mock_app: MockApp) -> None:
    client, state, _ = mock_app
    state.behavior.mode = Mode.down

    response = client.post(
        "/api/pay",
        json={"reference": "pay-1", "amount": "350.00"},
    )
    assert response.status_code == 503
    assert response.json() == {"error_code": "SERVICE_UNAVAILABLE"}
    assert state.request_log[0].response_status == 503


def test_drop_request_logs_null_status_even_when_endpoint_returns_504(
    mock_app: MockApp,
) -> None:
    client, state, _ = mock_app
    state.behavior.mode = Mode.drop_request

    response = client.post(
        "/api/pay",
        json={"reference": "pay-1", "amount": "350.00"},
    )
    assert response.status_code == 504
    assert state.request_log[0].response_status is None


def test_next_id_uses_six_digits_and_independent_prefix_counters(
    mock_app: MockApp,
) -> None:
    _, state, _ = mock_app
    assert state.next_id("EC-TX-") == "EC-TX-000001"
    assert state.next_id("AQ-TX-") == "AQ-TX-000001"
    assert state.next_id("EC-TX-") == "EC-TX-000002"


@pytest.mark.parametrize(
    "value",
    ["350", "350.5", 350.0, "-1.00", "abc", None],
)
def test_parse_pounds_rejects_invalid_values(value: object) -> None:
    assert parse_pounds(value) is None


def test_parse_pounds_accepts_decimal_string() -> None:
    assert parse_pounds("350.00") == Decimal("350.00")


def test_format_pounds_uses_two_decimal_places() -> None:
    assert format_pounds(Decimal("350")) == "350.00"


@pytest.mark.parametrize(
    ("piasters", "expected"),
    [
        (35000, Decimal("350.00")),
        (1, Decimal("0.01")),
        (35001, Decimal("350.01")),
    ],
)
def test_piasters_convert_to_exact_decimal_pounds(
    piasters: int,
    expected: Decimal,
) -> None:
    converter = getattr(money, "piasters_to_pounds", None)
    assert callable(converter)
    assert converter(piasters) == expected


@pytest.mark.parametrize(
    ("pounds", "expected"),
    [
        (Decimal("350.00"), 35000),
        (Decimal("0.01"), 1),
        (Decimal("350.01"), 35001),
    ],
)
def test_exact_decimal_pounds_convert_to_piasters(
    pounds: Decimal,
    expected: int,
) -> None:
    converter = getattr(money, "pounds_to_piasters", None)
    assert callable(converter)
    assert converter(pounds) == expected


def test_iso_utc_parsing_and_formatting() -> None:
    parsed = parse_iso_utc("2026-12-10T09:30:00Z")
    assert parsed == datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
    assert iso_utc(datetime(2026, 12, 10, 11, 30, tzinfo=timezone(timedelta(hours=2)))) == (
        "2026-12-10T09:30:00Z"
    )
    assert utc_now().utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    "value",
    [
        None,
        123,
        "2026-12-10T09:30:00",
        "2026-12-10T09:30:00+00:00",
        "2026-02-30T09:30:00Z",
        "2026-12-10T09:30Z",
    ],
)
def test_parse_iso_utc_rejects_invalid_values(value: object) -> None:
    assert parse_iso_utc(value) is None


def test_settlement_csv_contains_exact_rows_and_excludes_non_settled_payments(
    mock_app: MockApp,
) -> None:
    client, state, clock = mock_app
    client.post("/api/pay", json={"reference": "pay-2", "amount": "120.50"})
    clock.set(datetime(2026, 12, 10, 10, 0, tzinfo=UTC))
    client.post("/api/pay", json={"reference": "pay-1", "amount": "350.00"})
    state.payments["refused"] = _payment(
        "refused", "10.00", "REFUSED", clock(), "TEST-TX-000003"
    )
    state.payments["future"] = _payment(
        "future", "10.00", "PAID", clock() + timedelta(seconds=1), "TEST-TX-000004"
    )
    state.payments["other-day"] = _payment(
        "other-day",
        "10.00",
        "PAID",
        datetime(2026, 12, 11, 0, 0, tzinfo=UTC),
        "TEST-TX-000005",
    )

    assert build_settlement_csv(state, datetime(2026, 12, 10).date()) == (
        "biller_code,biller_transaction_id,reference,amount,status,paid_at\n"
        "TESTCO,TEST-TX-000001,pay-2,120.50,PAID,2026-12-10T09:30:00Z\n"
        "TESTCO,TEST-TX-000002,pay-1,350.00,PAID,2026-12-10T10:00:00Z\n"
    )
    assert HEADER == [
        "biller_code",
        "biller_transaction_id",
        "reference",
        "amount",
        "status",
        "paid_at",
    ]


def test_settlement_csv_is_header_only_when_no_rows(mock_app: MockApp) -> None:
    _, state, _ = mock_app
    assert build_settlement_csv(state, datetime(2026, 12, 10).date()) == (
        "biller_code,biller_transaction_id,reference,amount,status,paid_at\n"
    )


def test_tamper_add_remove_change_and_persists_across_gets(mock_app: MockApp) -> None:
    client, state, _ = mock_app
    client.post("/api/pay", json={"reference": "remove-me", "amount": "350.00"})
    client.post("/api/pay", json={"reference": "change-me", "amount": "120.50"})
    response = client.post(
        "/_control/settlement/tamper",
        json={
            "date": TEST_DATE,
            "add": [
                {
                    "biller_transaction_id": "TEST-TX-000099",
                    "reference": "added-with-time",
                    "amount": "50.00",
                    "paid_at": "2026-12-10T08:00:00Z",
                },
                {
                    "biller_transaction_id": "TEST-TX-000100",
                    "reference": "added-default-time",
                    "amount": "60.00",
                },
            ],
            "remove": ["remove-me"],
            "change_amount": {"change-me": "119.50"},
        },
    )
    assert response.status_code == 200

    first = client.get("/_control/settlement", params={"date": TEST_DATE})
    second = client.get("/_control/settlement", params={"date": TEST_DATE})
    expected = (
        "biller_code,biller_transaction_id,reference,amount,status,paid_at\n"
        "TESTCO,TEST-TX-000099,added-with-time,50.00,PAID,2026-12-10T08:00:00Z\n"
        "TESTCO,TEST-TX-000002,change-me,119.50,PAID,2026-12-10T09:30:00Z\n"
        "TESTCO,TEST-TX-000100,added-default-time,60.00,PAID,2026-12-10T12:00:00Z\n"
    )
    assert first.status_code == 200
    assert first.headers["content-type"] == "text/csv; charset=utf-8"
    assert first.text == expected
    assert second.text == expected
    assert TEST_DATE in {day.isoformat() for day in state.tamper}


def test_second_tamper_post_replaces_rule_for_same_date(mock_app: MockApp) -> None:
    client, state, _ = mock_app
    client.post(
        "/_control/settlement/tamper",
        json={
            "date": TEST_DATE,
            "add": [
                {
                    "biller_transaction_id": "ONE",
                    "reference": "first",
                    "amount": "1.00",
                }
            ],
        },
    )
    response = client.post(
        "/_control/settlement/tamper",
        json={
            "date": TEST_DATE,
            "add": [
                {
                    "biller_transaction_id": "TWO",
                    "reference": "second",
                    "amount": "2.00",
                }
            ],
        },
    )
    assert response.status_code == 200
    assert [line.reference for line in state.tamper[datetime(2026, 12, 10).date()].add] == [
        "second"
    ]


def test_delete_tamper_and_reset_clear_rules(mock_app: MockApp) -> None:
    client, state, _ = mock_app
    state.tamper[datetime(2026, 12, 10).date()] = TamperRule(
        add=[TamperAddLine("TX", "ref", Decimal("1.00"), None)]
    )
    response = client.delete("/_control/settlement/tamper")
    assert response.status_code == 200
    assert state.tamper == {}

    state.tamper[datetime(2026, 12, 10).date()] = TamperRule()
    response = client.post("/_control/reset")
    assert response.status_code == 200
    assert state.tamper == {}


@pytest.mark.parametrize("params", [{}, {"date": "2026-02-30"}, {"date": "10-12-2026"}])
def test_settlement_rejects_missing_or_invalid_date(
    mock_app: MockApp,
    params: dict[str, str],
) -> None:
    client, _, _ = mock_app
    response = client.get("/_control/settlement", params=params)
    assert response.status_code == 400
    assert response.json() == {"error_code": "INVALID_REQUEST"}


@pytest.mark.parametrize(
    "payload",
    [
        {
            "date": TEST_DATE,
            "add": [
                {
                    "biller_transaction_id": "TX",
                    "reference": "ref",
                    "amount": "1.0",
                }
            ],
        },
        {
            "date": TEST_DATE,
            "add": [
                {
                    "biller_transaction_id": "TX",
                    "reference": "ref",
                    "amount": "1.00",
                    "paid_at": "2026-12-10T09:30:00",
                }
            ],
        },
        {"date": TEST_DATE, "change_amount": {"ref": "119.5"}},
    ],
)
def test_tamper_rejects_invalid_amount_or_paid_at(
    mock_app: MockApp,
    payload: dict[str, Any],
) -> None:
    client, _, _ = mock_app
    response = client.post("/_control/settlement/tamper", json=payload)
    assert response.status_code == 400
    assert response.json() == {"error_code": "INVALID_REQUEST"}
