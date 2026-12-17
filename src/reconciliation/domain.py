from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from io import StringIO
from typing import Protocol
from uuid import UUID

MISSING_IN_PAYLINK = "MISSING_IN_PAYLINK"
MISSING_IN_SETTLEMENT = "MISSING_IN_SETTLEMENT"
AMOUNT_MISMATCH = "AMOUNT_MISMATCH"
STATUS_MISMATCH = "STATUS_MISMATCH"
DUPLICATE_IN_SETTLEMENT = "DUPLICATE_IN_SETTLEMENT"
UNKNOWN_NOT_SETTLED = "UNKNOWN_NOT_SETTLED"

STATE_COMPLETED = "COMPLETED"
STATE_FAILED = "FAILED"
STATE_UNKNOWN = "UNKNOWN"

SETTLEMENT_HEADER = [
    "biller_code",
    "biller_transaction_id",
    "reference",
    "amount",
    "status",
    "paid_at",
]

_AMOUNT_PATTERN = re.compile(r"^\d+\.\d{2}$")
_PAID_AT_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class SettlementFormatError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class SettlementLine:
    biller_code: str
    biller_transaction_id: str
    reference: str
    amount: Decimal
    status: str
    paid_at: datetime


def parse_settlement_csv(text: str) -> list[SettlementLine]:
    reader = csv.reader(StringIO(text, newline=""), strict=True)
    try:
        header = next(reader, None)
        if header != SETTLEMENT_HEADER:
            raise SettlementFormatError("Settlement CSV header does not match contract")
        rows = list(reader)
    except csv.Error as exc:
        data_row = max(reader.line_num - 1, 1)
        raise SettlementFormatError(
            f"Invalid CSV at data row {data_row}: {exc}"
        ) from exc

    while rows and not rows[-1]:
        rows.pop()

    lines: list[SettlementLine] = []
    for row_number, row in enumerate(rows, start=1):
        if len(row) != len(SETTLEMENT_HEADER) or any(not field.strip() for field in row):
            raise SettlementFormatError(
                f"Invalid field count or empty field at data row {row_number}"
            )

        biller_code, transaction_id, reference, raw_amount, status, raw_paid_at = row
        if not transaction_id or not reference:
            raise SettlementFormatError(
                f"Empty identifier at data row {row_number}"
            )
        if _AMOUNT_PATTERN.fullmatch(raw_amount) is None:
            raise SettlementFormatError(f"Invalid amount at data row {row_number}")
        if status != "PAID":
            raise SettlementFormatError(f"Invalid status at data row {row_number}")
        if _PAID_AT_PATTERN.fullmatch(raw_paid_at) is None:
            raise SettlementFormatError(f"Invalid paid_at at data row {row_number}")

        try:
            paid_at = datetime.strptime(raw_paid_at, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=UTC
            )
        except ValueError as exc:
            raise SettlementFormatError(
                f"Invalid paid_at at data row {row_number}"
            ) from exc

        lines.append(
            SettlementLine(
                biller_code=biller_code,
                biller_transaction_id=transaction_id,
                reference=reference,
                amount=Decimal(raw_amount),
                status=status,
                paid_at=paid_at,
            )
        )
    return lines


@dataclass(frozen=True, slots=True)
class PaymentSnapshot:
    payment_id: UUID
    reference: str
    biller_code: str
    biller_transaction_id: str | None
    amount: Decimal
    state: str


@dataclass(frozen=True, slots=True)
class Difference:
    difference_type: str
    payment_id: UUID | None
    biller_transaction_id: str | None
    details: str


@dataclass(frozen=True, slots=True)
class ReconciliationReport:
    report_id: UUID
    report_date: date
    biller_code: str
    matched_count: int
    differences: tuple[Difference, ...]

    @property
    def difference_count(self) -> int:
        return len(self.differences)


class PaymentDirectory(Protocol):
    async def find_by_biller_transaction_id(
        self,
        biller_code: str,
        biller_transaction_id: str,
    ) -> PaymentSnapshot | None: ...

    async def find_by_reference(self, reference: str) -> PaymentSnapshot | None: ...

    async def list_for_day(
        self,
        biller_code: str,
        day: date,
    ) -> list[PaymentSnapshot]: ...


class PaymentResolver(Protocol):
    async def confirm_unknown(
        self,
        payment_id: UUID,
        biller_transaction_id: str,
    ) -> None: ...

    async def fail_unknown(self, payment_id: UUID, reason: str) -> None: ...


class ReconciliationRepository(Protocol):
    async def save(
        self,
        report: ReconciliationReport,
        lines: list[SettlementLine],
        settlement_date: date,
    ) -> None: ...
