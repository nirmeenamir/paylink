from __future__ import annotations

from collections import Counter
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from src.biller_catalog import get_biller_code
from src.fees import CommissionService, build_commission_service
from src.shared.money import Money

from ..repository import (
    completed_payment_summaries_on,
    failed_payment_service_ids_on,
)
from ..schema import BillerFailureCount, DailyTotalsResponse


async def get_daily_totals(
    db: AsyncSession,
    report_date: date,
    *,
    commission_service: CommissionService | None = None,
) -> DailyTotalsResponse:
    completed = await completed_payment_summaries_on(db, report_date)
    payments_total = Money.zero()
    fees_earned = Money.zero()
    for _, amount, fee_amount in completed:
        payments_total = payments_total + amount
        fees_earned = fees_earned + fee_amount

    commissions = commission_service or build_commission_service(db)
    commissions_paid = await commissions.total_for_payments(
        [payment_id for payment_id, _, _ in completed]
    )

    counts_by_service = Counter(await failed_payment_service_ids_on(db, report_date))
    counts_by_code: dict[str, int] = {}
    for service_id, count in counts_by_service.items():
        code = await get_biller_code(db, service_id)
        counts_by_code[code] = counts_by_code.get(code, 0) + count
    failures = [
        BillerFailureCount(biller_code=code, failure_count=count)
        for code, count in sorted(counts_by_code.items())
    ]

    return DailyTotalsResponse(
        report_date=report_date,
        payments_count=len(completed),
        payments_total=payments_total,
        fees_earned=fees_earned,
        commissions_paid=commissions_paid,
        failures_by_biller=failures,
    )


__all__ = ["get_daily_totals"]
