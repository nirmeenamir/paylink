from __future__ import annotations

import csv
from datetime import UTC, date, datetime
from decimal import Decimal
from io import StringIO
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.biller_catalog.models import BillerModel, BillerServiceModel
from src.identity.models import User
from src.payment.models import Payment, PaymentStatus, PaymentStatusHistory
from src.reconciliation.adapters.payment import (
    SqlPaymentDirectory,
    SqlPaymentResolver,
    build_reconciliation_service,
)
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
    Difference,
    ReconciliationReport,
    SettlementLine,
)
from src.reconciliation.models import (
    ReconciliationDifferenceRecord,
    ReconciliationReportRecord,
    SettlementRecord,
)
from src.shared.money import Money

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

SETTLEMENT_DAY = date(2026, 12, 10)


async def _seed_user(session: AsyncSession) -> User:
    token = uuid4().hex
    user = User(
        full_name="Reconciliation Test",
        phone=f"015{token[:8]}",
        email=f"reconciliation-{token}@example.org",
        password_hash="not-used",
    )
    session.add(user)
    await session.flush()
    return user


async def _seed_service(
    session: AsyncSession,
    code: str | None = None,
) -> tuple[str, BillerServiceModel]:
    biller_code = code or f"EL{uuid4().hex[:8].upper()}"
    biller = BillerModel(
        code=biller_code,
        name="Reconciliation Biller",
        protocol="REST",
    )
    session.add(biller)
    await session.flush()

    service = BillerServiceModel(
        biller_id=biller.id,
        name="Electricity",
        min_amount=Money("1.00"),
        max_amount=Money("10000.00"),
    )
    session.add(service)
    await session.flush()
    return biller_code, service


async def _seed_payment(
    session: AsyncSession,
    user: User,
    service: BillerServiceModel,
    *,
    amount: str = "100.00",
    state: PaymentStatus = PaymentStatus.COMPLETED,
    reference: str | None = None,
    transaction_id: str | None = None,
    created_at: datetime | None = None,
) -> Payment:
    token = uuid4().hex
    payment_amount = Money(amount)
    payment = Payment(
        reference=reference or f"PL-{token}",
        idempotency_key=f"idem-{token}",
        customer_id=user.id,
        service_id=service.id,
        bill_reference=f"BILL-{token}",
        amount=payment_amount,
        total_amount=payment_amount,
        state=state,
        biller_transaction_id=transaction_id,
        created_at=created_at or datetime(2026, 12, 10, 12, tzinfo=UTC),
    )
    session.add(payment)
    await session.flush()
    return payment


def _csv_text(biller_code: str, *rows: tuple[str, str, str, str, str, str]) -> str:
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(SETTLEMENT_HEADER)
    writer.writerows(rows)
    return output.getvalue()


def _settlement_row(
    biller_code: str,
    transaction_id: str,
    reference: str,
    amount: str,
) -> tuple[str, str, str, str, str, str]:
    return (
        biller_code,
        transaction_id,
        reference,
        amount,
        "PAID",
        "2026-12-10T09:30:00Z",
    )


@pytest.mark.asyncio
async def test_repository_saves_report_lines_and_differences(
    reconciliation_session: AsyncSession,
) -> None:
    from src.reconciliation.repository import SqlReconciliationRepository

    report_id = uuid4()
    payment_id = uuid4()
    report = ReconciliationReport(
        report_id=report_id,
        report_date=SETTLEMENT_DAY,
        biller_code="ELECTROCO",
        matched_count=2,
        differences=(
            Difference(
                difference_type=AMOUNT_MISMATCH,
                payment_id=payment_id,
                biller_transaction_id="EC-TX-1",
                details="Settlement and PayLink amounts differ.",
            ),
            Difference(
                difference_type=MISSING_IN_PAYLINK,
                payment_id=None,
                biller_transaction_id="EC-TX-2",
                details="No matching payment.",
            ),
        ),
    )
    lines = [
        SettlementLine(
            biller_code="ELECTROCO",
            biller_transaction_id="EC-TX-1",
            reference="PL-1",
            amount=Decimal("101.23"),
            status="PAID",
            paid_at=datetime(2026, 12, 10, 9, 30, tzinfo=UTC),
        ),
        SettlementLine(
            biller_code="ELECTROCO",
            biller_transaction_id="EC-TX-2",
            reference="PL-2",
            amount=Decimal("80.05"),
            status="PAID",
            paid_at=datetime(2026, 12, 10, 10, 30, tzinfo=UTC),
        ),
    ]

    await SqlReconciliationRepository(reconciliation_session).save(
        report,
        lines,
        SETTLEMENT_DAY,
    )

    saved_report = await reconciliation_session.get(
        ReconciliationReportRecord, report_id
    )
    saved_lines = (
        await reconciliation_session.scalars(
            select(SettlementRecord).where(SettlementRecord.report_id == report_id)
        )
    ).all()
    saved_differences = (
        await reconciliation_session.scalars(
            select(ReconciliationDifferenceRecord).where(
                ReconciliationDifferenceRecord.report_id == report_id
            )
        )
    ).all()

    assert saved_report is not None
    assert saved_report.matched_count == 2
    assert saved_report.difference_count == 2
    assert len(saved_lines) == 2
    assert [line.amount for line in saved_lines] == [
        Money("101.23"),
        Money("80.05"),
    ]
    assert all(isinstance(line.amount, Money) for line in saved_lines)
    assert {line.settlement_date for line in saved_lines} == {SETTLEMENT_DAY}
    assert len(saved_differences) == 2
    assert {difference.payment_id for difference in saved_differences} == {
        payment_id,
        None,
    }


@pytest.mark.asyncio
async def test_directory_filters_biller_and_utc_day_including_failed(
    reconciliation_session: AsyncSession,
) -> None:
    user = await _seed_user(reconciliation_session)
    biller_code, service = await _seed_service(reconciliation_session)
    other_code, other_service = await _seed_service(reconciliation_session)

    included = [
        await _seed_payment(
            reconciliation_session,
            user,
            service,
            reference="PL-AT-UTC-START",
            transaction_id="TX-START",
            created_at=datetime(2026, 12, 10, 0, 0, tzinfo=UTC),
        ),
        await _seed_payment(
            reconciliation_session,
            user,
            service,
            state=PaymentStatus.FAILED,
            reference="PL-FAILED",
            transaction_id="TX-FAILED",
            created_at=datetime(2026, 12, 10, 11, 0, tzinfo=UTC),
        ),
        await _seed_payment(
            reconciliation_session,
            user,
            service,
            reference="PL-BEFORE-NEXT-DAY",
            transaction_id="TX-END",
            created_at=datetime(2026, 12, 10, 23, 59, 59, tzinfo=UTC),
        ),
    ]
    excluded = [
        await _seed_payment(
            reconciliation_session,
            user,
            service,
            reference="PL-PREVIOUS-DAY",
            created_at=datetime(2026, 12, 9, 23, 59, 59, tzinfo=UTC),
        ),
        await _seed_payment(
            reconciliation_session,
            user,
            service,
            reference="PL-NEXT-DAY",
            created_at=datetime(2026, 12, 11, 0, 0, tzinfo=UTC),
        ),
        await _seed_payment(
            reconciliation_session,
            user,
            other_service,
            reference="PL-OTHER-BILLER",
            created_at=datetime(2026, 12, 10, 12, 0, tzinfo=UTC),
        ),
    ]

    directory = SqlPaymentDirectory(reconciliation_session)
    snapshots = await directory.list_for_day(biller_code, SETTLEMENT_DAY)
    failed_snapshot = await directory.find_by_biller_transaction_id(
        biller_code,
        "TX-FAILED",
    )
    wrong_biller_snapshot = await directory.find_by_biller_transaction_id(
        other_code,
        "TX-FAILED",
    )
    reference_snapshot = await directory.find_by_reference("PL-FAILED")

    assert {snapshot.payment_id for snapshot in snapshots} == {
        payment.id for payment in included
    }
    assert not ({snapshot.payment_id for snapshot in snapshots} & {
        payment.id for payment in excluded
    })
    assert {snapshot.state for snapshot in snapshots} >= {
        STATE_COMPLETED,
        STATE_FAILED,
    }
    assert failed_snapshot is not None
    assert failed_snapshot.state == STATE_FAILED
    assert wrong_biller_snapshot is None
    assert reference_snapshot is not None
    assert reference_snapshot.biller_code == biller_code


@pytest.mark.asyncio
async def test_resolver_confirms_only_unknown_and_rejects_unsafe_failure(
    reconciliation_session: AsyncSession,
) -> None:
    user = await _seed_user(reconciliation_session)
    _, service = await _seed_service(reconciliation_session)
    unknown = await _seed_payment(
        reconciliation_session,
        user,
        service,
        state=PaymentStatus.UNKNOWN,
    )
    completed = await _seed_payment(
        reconciliation_session,
        user,
        service,
        state=PaymentStatus.COMPLETED,
    )
    unhandled = await _seed_payment(
        reconciliation_session,
        user,
        service,
        state=PaymentStatus.UNKNOWN,
    )
    resolver = SqlPaymentResolver(reconciliation_session)

    await resolver.confirm_unknown(unknown.id, "EC-TX-CONFIRMED")
    await resolver.confirm_unknown(completed.id, "EC-TX-IGNORED")
    with pytest.raises(NotImplementedError, match="releases held wallet funds"):
        await resolver.fail_unknown(unhandled.id, "not listed")

    await reconciliation_session.refresh(unknown)
    await reconciliation_session.refresh(completed)
    await reconciliation_session.refresh(unhandled)
    history = (
        await reconciliation_session.scalars(
            select(PaymentStatusHistory).where(
                PaymentStatusHistory.payment_id == unknown.id
            )
        )
    ).all()
    completed_history_count = await reconciliation_session.scalar(
        select(func.count())
        .select_from(PaymentStatusHistory)
        .where(PaymentStatusHistory.payment_id == completed.id)
    )

    assert unknown.state == PaymentStatus.COMPLETED
    assert unknown.biller_transaction_id == "EC-TX-CONFIRMED"
    assert completed.state == PaymentStatus.COMPLETED
    assert completed.biller_transaction_id is None
    assert completed_history_count == 0
    assert unhandled.state == PaymentStatus.UNKNOWN
    assert len(history) == 1
    assert history[0].from_state == PaymentStatus.UNKNOWN
    assert history[0].to_state == PaymentStatus.COMPLETED


@pytest.mark.asyncio
async def test_service_end_to_end_persists_differences_and_only_confirms_unknown(
    reconciliation_session: AsyncSession,
) -> None:
    user = await _seed_user(reconciliation_session)
    biller_code, service = await _seed_service(reconciliation_session)

    missing_settlement = await _seed_payment(
        reconciliation_session,
        user,
        service,
        reference="PL-MISSING-SETTLEMENT",
        transaction_id="TX-MISSING-SETTLEMENT",
        amount="40.00",
    )
    amount_mismatch = await _seed_payment(
        reconciliation_session,
        user,
        service,
        reference="PL-AMOUNT-MISMATCH",
        transaction_id="TX-AMOUNT-MISMATCH",
        amount="50.00",
    )
    failed = await _seed_payment(
        reconciliation_session,
        user,
        service,
        state=PaymentStatus.FAILED,
        reference="PL-FAILED-LISTED",
        transaction_id="TX-FAILED-LISTED",
        amount="60.00",
    )
    unknown_listed = await _seed_payment(
        reconciliation_session,
        user,
        service,
        state=PaymentStatus.UNKNOWN,
        reference="PL-UNKNOWN-LISTED",
        amount="25.00",
    )
    duplicate_target = await _seed_payment(
        reconciliation_session,
        user,
        service,
        reference="PL-DUPLICATE-TARGET",
        transaction_id="TX-DUPLICATE",
        amount="80.00",
    )
    unknown_unlisted = await _seed_payment(
        reconciliation_session,
        user,
        service,
        state=PaymentStatus.UNKNOWN,
        reference="PL-UNKNOWN-UNLISTED",
        created_at=datetime(2026, 12, 11, 12, 0, tzinfo=UTC),
    )

    service_layer = build_reconciliation_service(reconciliation_session)
    csv_text = _csv_text(
        biller_code,
        _settlement_row(
            biller_code,
            "TX-MISSING-IN-PAYLINK",
            "PL-NOT-IN-PAYLINK",
            "10.00",
        ),
        _settlement_row(
            biller_code,
            "TX-AMOUNT-MISMATCH",
            "PL-AMOUNT-MISMATCH",
            "51.00",
        ),
        _settlement_row(
            biller_code,
            "TX-FAILED-LISTED",
            "PL-FAILED-LISTED",
            "60.00",
        ),
        _settlement_row(
            biller_code,
            "TX-UNKNOWN-CONFIRMED",
            "PL-UNKNOWN-LISTED",
            "25.00",
        ),
        _settlement_row(
            biller_code,
            "TX-DUPLICATE",
            "PL-DUPLICATE-TARGET",
            "80.00",
        ),
        _settlement_row(
            biller_code,
            "TX-DUPLICATE",
            "PL-DUPLICATE-TARGET",
            "80.00",
        ),
    )

    report = await service_layer.run(biller_code, SETTLEMENT_DAY, csv_text)

    assert {
        difference.difference_type for difference in report.differences
    } == {
        MISSING_IN_PAYLINK,
        MISSING_IN_SETTLEMENT,
        AMOUNT_MISMATCH,
        STATUS_MISMATCH,
        DUPLICATE_IN_SETTLEMENT,
    }
    assert report.matched_count == 2
    assert report.difference_count == 5
    assert any(
        difference.payment_id == failed.id
        and difference.difference_type == STATUS_MISMATCH
        for difference in report.differences
    )
    assert any(
        difference.payment_id == missing_settlement.id
        and difference.difference_type == MISSING_IN_SETTLEMENT
        for difference in report.differences
    )

    saved_report = await reconciliation_session.get(
        ReconciliationReportRecord,
        report.report_id,
    )
    saved_lines = (
        await reconciliation_session.scalars(
            select(SettlementRecord).where(
                SettlementRecord.report_id == report.report_id
            )
        )
    ).all()
    saved_differences = (
        await reconciliation_session.scalars(
            select(ReconciliationDifferenceRecord).where(
                ReconciliationDifferenceRecord.report_id == report.report_id
            )
        )
    ).all()
    assert saved_report is not None
    assert len(saved_lines) == 6
    assert len(saved_differences) == 5

    await reconciliation_session.refresh(missing_settlement)
    await reconciliation_session.refresh(amount_mismatch)
    await reconciliation_session.refresh(failed)
    await reconciliation_session.refresh(unknown_listed)
    await reconciliation_session.refresh(duplicate_target)
    await reconciliation_session.refresh(unknown_unlisted)
    assert missing_settlement.state == PaymentStatus.COMPLETED
    assert amount_mismatch.state == PaymentStatus.COMPLETED
    assert failed.state == PaymentStatus.FAILED
    assert unknown_listed.state == PaymentStatus.COMPLETED
    assert unknown_listed.biller_transaction_id == "TX-UNKNOWN-CONFIRMED"
    assert duplicate_target.state == PaymentStatus.COMPLETED
    assert unknown_unlisted.state == PaymentStatus.UNKNOWN

    manual_review_report = await service_layer.run(
        biller_code,
        date(2026, 12, 11),
        _csv_text(biller_code),
    )
    unknown_difference = next(
        difference
        for difference in manual_review_report.differences
        if difference.difference_type == UNKNOWN_NOT_SETTLED
    )
    assert "manual review: automatic fail is not available" in unknown_difference.details
    assert unknown_difference.payment_id == unknown_unlisted.id
    saved_manual_review_report = await reconciliation_session.get(
        ReconciliationReportRecord,
        manual_review_report.report_id,
    )
    assert saved_manual_review_report is not None
    await reconciliation_session.refresh(unknown_unlisted)
    assert unknown_unlisted.state == PaymentStatus.UNKNOWN

    unchanged_states = {
        missing_settlement.id: STATE_COMPLETED,
        amount_mismatch.id: STATE_COMPLETED,
        failed.id: STATE_FAILED,
        duplicate_target.id: STATE_COMPLETED,
        unknown_listed.id: STATE_COMPLETED,
        unknown_unlisted.id: STATE_UNKNOWN,
    }
    for payment_id, expected_state in unchanged_states.items():
        payment = await reconciliation_session.get(Payment, payment_id)
        assert payment is not None
        assert payment.state.value == expected_state
