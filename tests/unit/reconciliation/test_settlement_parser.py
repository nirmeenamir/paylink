from datetime import UTC, datetime
from decimal import Decimal

import pytest

from src.reconciliation.domain import (
    SETTLEMENT_HEADER,
    SettlementFormatError,
    parse_settlement_csv,
)

pytestmark = pytest.mark.unit


def _csv_row(
    *,
    amount: str = "350.00",
    status: str = "PAID",
    reference: str = "PL-20261210-000123",
    paid_at: str = "2026-12-10T09:30:00Z",
) -> str:
    return (
        f"ELECTROCO,EC-TX-000001,{reference},{amount},{status},{paid_at}"
    )


def test_parser_accepts_two_rows_with_exact_decimal_and_utc_datetime() -> None:
    text = (
        ",".join(SETTLEMENT_HEADER)
        + "\n"
        + _csv_row()
        + "\n"
        + _csv_row(
            amount="80.25",
            reference="PL-20261210-000124",
            paid_at="2026-12-10T10:00:00Z",
        )
    )

    lines = parse_settlement_csv(text)

    assert len(lines) == 2
    assert lines[0].amount == Decimal("350.00")
    assert lines[0].paid_at == datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
    assert lines[1].amount == Decimal("80.25")
    assert lines[1].paid_at.tzinfo is UTC


def test_parser_accepts_header_only_file() -> None:
    assert parse_settlement_csv(",".join(SETTLEMENT_HEADER) + "\n") == []


def test_parser_rejects_wrong_header() -> None:
    with pytest.raises(SettlementFormatError):
        parse_settlement_csv("reference,biller_code\n")


@pytest.mark.parametrize("amount", ["350", "350.5", "abc"])
def test_parser_rejects_bad_amount(amount: str) -> None:
    with pytest.raises(SettlementFormatError):
        parse_settlement_csv(",".join(SETTLEMENT_HEADER) + "\n" + _csv_row(amount=amount))


def test_parser_rejects_bad_paid_at() -> None:
    text = ",".join(SETTLEMENT_HEADER) + "\n" + _csv_row(paid_at="2026-12-10")

    with pytest.raises(SettlementFormatError):
        parse_settlement_csv(text)


def test_parser_rejects_status_other_than_paid() -> None:
    text = ",".join(SETTLEMENT_HEADER) + "\n" + _csv_row(status="FAILED")

    with pytest.raises(SettlementFormatError):
        parse_settlement_csv(text)


def test_parser_rejects_empty_reference() -> None:
    text = ",".join(SETTLEMENT_HEADER) + "\n" + _csv_row(reference="")

    with pytest.raises(SettlementFormatError):
        parse_settlement_csv(text)


def test_parser_error_contains_one_based_data_row_number() -> None:
    text = ",".join(SETTLEMENT_HEADER) + "\n" + _csv_row(amount="350")

    with pytest.raises(SettlementFormatError, match="data row 1"):
        parse_settlement_csv(text)
