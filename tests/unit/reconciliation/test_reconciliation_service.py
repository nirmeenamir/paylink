from __future__ import annotations

import asyncio
import csv
from datetime import date
from decimal import Decimal
from io import StringIO
from uuid import UUID, uuid4

import pytest

from src.reconciliation.domain import (
    AMOUNT_MISMATCH,
    DUPLICATE_IN_SETTLEMENT,
    MISSING_IN_PAYLINK,
    MISSING_IN_SETTLEMENT,
    SETTLEMENT_HEADER,
    STATE_COMPLETED,
    STATE_FAILED,
    STATE_UNKNOWN,
    STATUS_MISMATCH,
    UNKNOWN_NOT_SETTLED,
    PaymentSnapshot,
    SettlementFormatError,
)
from src.reconciliation.service import ReconciliationService
from tests.fakes.reconciliation import (
    InMemoryPaymentDirectory,
    InMemoryReconciliationRepository,
    RecordingResolver,
)

pytestmark = pytest.mark.unit

DAY = date(2026, 12, 10)
BILLER_CODE = "ELECTROCO"


def _snapshot(
    *,
    state: str = STATE_COMPLETED,
    reference: str = "PL-20261210-000123",
    transaction_id: str | None = "EC-TX-000001",
    amount: str = "350.00",
    payment_id: UUID | None = None,
) -> PaymentSnapshot:
    return PaymentSnapshot(
        payment_id=payment_id or uuid4(),
        reference=reference,
        biller_code=BILLER_CODE,
        biller_transaction_id=transaction_id,
        amount=Decimal(amount),
        state=state,
    )


def _csv_rows(*rows: tuple[str, str, str, str, str, str]) -> str:
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(SETTLEMENT_HEADER)
    writer.writerows(rows)
    return output.getvalue()


def _line(
    *,
    transaction_id: str = "EC-TX-000001",
    reference: str = "PL-20261210-000123",
    amount: str = "350.00",
    biller_code: str = BILLER_CODE,
) -> tuple[str, str, str, str, str, str]:
    return (
        biller_code,
        transaction_id,
        reference,
        amount,
        "PAID",
        "2026-12-10T09:30:00Z",
    )


def _service(
    payments: list[PaymentSnapshot],
) -> tuple[
    ReconciliationService,
    InMemoryPaymentDirectory,
    RecordingResolver,
    InMemoryReconciliationRepository,
]:
    directory = InMemoryPaymentDirectory(payments)
    resolver = RecordingResolver()
    repository = InMemoryReconciliationRepository()
    return (
        ReconciliationService(directory, resolver, repository),
        directory,
        resolver,
        repository,
    )


def test_all_settlement_lines_match_completed_payments() -> None:
    async def scenario() -> None:
        first = _snapshot()
        second = _snapshot(
            reference="PL-20261210-000124",
            transaction_id="EC-TX-000002",
            amount="80.25",
        )
        service, _, _, repository = _service([first, second])

        report = await service.run(
            BILLER_CODE,
            DAY,
            _csv_rows(
                _line(),
                _line(
                    transaction_id="EC-TX-000002",
                    reference=second.reference,
                    amount="80.25",
                ),
            ),
        )

        assert report.matched_count == 2
        assert report.difference_count == 0
        assert len(repository.reports) == 1

    asyncio.run(scenario())


def test_match_uses_biller_transaction_id_first() -> None:
    async def scenario() -> None:
        payment = _snapshot(reference="PL-OTHER-REFERENCE")
        service, _, _, _ = _service([payment])

        report = await service.run(BILLER_CODE, DAY, _csv_rows(_line()))

        assert report.matched_count == 1
        assert report.differences == ()

    asyncio.run(scenario())


def test_match_falls_back_to_reference() -> None:
    async def scenario() -> None:
        payment = _snapshot(transaction_id="EC-TX-OTHER")
        service, _, _, _ = _service([payment])

        report = await service.run(BILLER_CODE, DAY, _csv_rows(_line()))

        assert report.matched_count == 1
        assert report.differences == ()

    asyncio.run(scenario())


def test_missing_in_paylink_is_reported() -> None:
    async def scenario() -> None:
        service, _, _, _ = _service([])

        report = await service.run(BILLER_CODE, DAY, _csv_rows(_line()))

        difference = report.differences[0]
        assert difference.difference_type == MISSING_IN_PAYLINK
        assert "PL-20261210-000123" in difference.details
        assert "350.00" in difference.details

    asyncio.run(scenario())


def test_amount_mismatch_does_not_call_resolver() -> None:
    async def scenario() -> None:
        payment = _snapshot(state=STATE_UNKNOWN)
        service, _, resolver, _ = _service([payment])

        report = await service.run(
            BILLER_CODE,
            DAY,
            _csv_rows(_line(amount="351.00")),
        )

        assert report.differences[0].difference_type == AMOUNT_MISMATCH
        assert "351.00" in report.differences[0].details
        assert "350.00" in report.differences[0].details
        assert resolver.confirm_calls == []
        assert resolver.fail_calls == []

    asyncio.run(scenario())


@pytest.mark.parametrize("state", [STATE_FAILED, "REFUNDED"])
def test_settlement_listing_noncompleted_payment_is_status_mismatch(state: str) -> None:
    async def scenario() -> None:
        payment = _snapshot(state=state)
        service, directory, resolver, _ = _service([payment])

        report = await service.run(BILLER_CODE, DAY, _csv_rows(_line()))

        assert len(report.differences) == 1
        assert report.differences[0].difference_type == STATUS_MISMATCH
        assert report.differences[0].payment_id == payment.payment_id
        assert f"state {state}" in report.differences[0].details
        assert resolver.confirm_calls == []
        assert resolver.fail_calls == []
        assert directory.payments[0].state == state

    asyncio.run(scenario())


def test_listed_unknown_is_confirmed_and_counted_as_matched() -> None:
    async def scenario() -> None:
        payment = _snapshot(state=STATE_UNKNOWN, transaction_id=None)
        service, _, resolver, _ = _service([payment])

        report = await service.run(BILLER_CODE, DAY, _csv_rows(_line()))

        assert report.matched_count == 1
        assert report.differences == ()
        assert resolver.confirm_calls == [(payment.payment_id, "EC-TX-000001")]

    asyncio.run(scenario())


def test_unknown_not_listed_is_failed_and_reported() -> None:
    async def scenario() -> None:
        payment = _snapshot(state=STATE_UNKNOWN)
        service, _, resolver, _ = _service([payment])

        report = await service.run(BILLER_CODE, DAY, _csv_rows())

        assert report.differences[0].difference_type == UNKNOWN_NOT_SETTLED
        assert resolver.fail_calls == [
            (payment.payment_id, "not listed in the settlement file")
        ]

    asyncio.run(scenario())


def test_unknown_not_listed_when_automatic_failure_is_unavailable() -> None:
    async def scenario() -> None:
        listed = _snapshot()
        unknown = _snapshot(
            state=STATE_UNKNOWN,
            reference="PL-20261210-000124",
            transaction_id="EC-TX-UNKNOWN",
        )
        completed = _snapshot(
            reference="PL-20261210-000125",
            transaction_id="EC-TX-000003",
        )
        directory = InMemoryPaymentDirectory([listed, unknown, completed])

        class UnsupportedFailureResolver(RecordingResolver):
            async def fail_unknown(self, payment_id: UUID, reason: str) -> None:
                self.fail_calls.append((payment_id, reason))
                raise NotImplementedError("safe failure transition unavailable")

        resolver = UnsupportedFailureResolver()
        repository = InMemoryReconciliationRepository()
        service = ReconciliationService(directory, resolver, repository)

        report = await service.run(BILLER_CODE, DAY, _csv_rows(_line()))

        unknown_difference = next(
            difference
            for difference in report.differences
            if difference.difference_type == UNKNOWN_NOT_SETTLED
        )
        assert "manual review: automatic fail is not available" in unknown_difference.details
        assert unknown_difference.payment_id == unknown.payment_id
        assert any(
            difference.difference_type == MISSING_IN_SETTLEMENT
            and difference.payment_id == completed.payment_id
            for difference in report.differences
        )
        assert report.matched_count == 1
        assert unknown.state == STATE_UNKNOWN
        assert resolver.fail_calls == [
            (unknown.payment_id, "not listed in the settlement file")
        ]
        assert repository.reports == [report]

    asyncio.run(scenario())


def test_completed_payment_not_listed_is_reported() -> None:
    async def scenario() -> None:
        payment = _snapshot()
        service, _, _, _ = _service([payment])

        report = await service.run(BILLER_CODE, DAY, _csv_rows())

        assert report.differences[0].difference_type == MISSING_IN_SETTLEMENT
        assert report.differences[0].payment_id == payment.payment_id

    asyncio.run(scenario())


def test_duplicate_settlement_line_is_reported_and_skipped() -> None:
    async def scenario() -> None:
        payment = _snapshot()
        service, _, _, _ = _service([payment])

        report = await service.run(
            BILLER_CODE,
            DAY,
            _csv_rows(_line(), _line(reference="PL-OTHER-REFERENCE")),
        )

        assert report.matched_count == 1
        assert report.differences[0].difference_type == DUPLICATE_IN_SETTLEMENT

    asyncio.run(scenario())


def test_wrong_biller_code_raises_and_saves_nothing() -> None:
    async def scenario() -> None:
        service, _, _, repository = _service([])

        with pytest.raises(SettlementFormatError, match="unexpected biller_code"):
            await service.run(
                BILLER_CODE,
                DAY,
                _csv_rows(_line(biller_code="AQUACO")),
            )

        assert repository.saved == []

    asyncio.run(scenario())


def test_bad_csv_raises_and_saves_nothing() -> None:
    async def scenario() -> None:
        service, _, _, repository = _service([])

        with pytest.raises(SettlementFormatError):
            await service.run(BILLER_CODE, DAY, "wrong,header\n")

        assert repository.saved == []

    asyncio.run(scenario())


def test_second_run_after_unknown_resolution_has_same_counts() -> None:
    async def scenario() -> None:
        payment = _snapshot(state=STATE_UNKNOWN, transaction_id=None)
        service, directory, resolver, _ = _service([payment])
        csv_text = _csv_rows(_line())

        first = await service.run(BILLER_CODE, DAY, csv_text)
        directory.payments[0] = _snapshot(
            state=STATE_COMPLETED,
            reference=payment.reference,
            transaction_id="EC-TX-000001",
            payment_id=payment.payment_id,
        )
        second = await service.run(BILLER_CODE, DAY, csv_text)

        assert (first.matched_count, first.difference_count) == (
            second.matched_count,
            second.difference_count,
        )
        assert resolver.confirm_calls == [(payment.payment_id, "EC-TX-000001")]

    asyncio.run(scenario())


def test_empty_settlement_and_empty_day_produce_empty_report() -> None:
    async def scenario() -> None:
        service, _, _, _ = _service([])

        report = await service.run(BILLER_CODE, DAY, _csv_rows())

        assert report.matched_count == 0
        assert report.difference_count == 0

    asyncio.run(scenario())


def test_mixed_report_counts_matched_and_differences() -> None:
    async def scenario() -> None:
        completed = _snapshot()
        unknown = _snapshot(
            state=STATE_UNKNOWN,
            reference="PL-20261210-000124",
            transaction_id=None,
            amount="80.00",
        )
        not_listed = _snapshot(
            reference="PL-20261210-000125",
            transaction_id="EC-TX-000003",
        )
        service, _, _, _ = _service([completed, unknown, not_listed])

        report = await service.run(
            BILLER_CODE,
            DAY,
            _csv_rows(
                _line(),
                _line(
                    transaction_id="EC-TX-000002",
                    reference=unknown.reference,
                    amount="80.00",
                ),
                _line(
                    transaction_id="EC-TX-MISSING",
                    reference="PL-UNKNOWN",
                ),
            ),
        )

        assert report.matched_count == 2
        assert report.difference_count == 2
        assert report.matched_count + report.difference_count == 4

    asyncio.run(scenario())
