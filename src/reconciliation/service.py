from __future__ import annotations

from datetime import date
from uuid import UUID, uuid4

from src.reconciliation.domain import (
    AMOUNT_MISMATCH,
    DUPLICATE_IN_SETTLEMENT,
    MISSING_IN_PAYLINK,
    MISSING_IN_SETTLEMENT,
    STATE_COMPLETED,
    STATE_UNKNOWN,
    STATUS_MISMATCH,
    UNKNOWN_NOT_SETTLED,
    Difference,
    PaymentDirectory,
    PaymentResolver,
    ReconciliationReport,
    ReconciliationRepository,
    SettlementFormatError,
    parse_settlement_csv,
)


class ReconciliationService:
    def __init__(
        self,
        directory: PaymentDirectory,
        resolver: PaymentResolver,
        repository: ReconciliationRepository,
    ) -> None:
        self.directory = directory
        self.resolver = resolver
        self.repository = repository

    async def run(
        self,
        biller_code: str,
        day: date,
        csv_text: str,
    ) -> ReconciliationReport:
        lines = parse_settlement_csv(csv_text)
        for line in lines:
            if line.biller_code != biller_code:
                raise SettlementFormatError(
                    f"unexpected biller_code {line.biller_code!r}; expected {biller_code!r}"
                )

        differences: list[Difference] = []
        seen_transaction_ids: set[str] = set()
        line_matched_payment_ids: set[UUID] = set()
        matched_count = 0

        for line in lines:
            if line.biller_transaction_id in seen_transaction_ids:
                differences.append(
                    Difference(
                        difference_type=DUPLICATE_IN_SETTLEMENT,
                        payment_id=None,
                        biller_transaction_id=line.biller_transaction_id,
                        details=(
                            "Settlement contains a repeated biller transaction ID "
                            f"{line.biller_transaction_id}."
                        ),
                    )
                )
                continue
            seen_transaction_ids.add(line.biller_transaction_id)

            snapshot = await self.directory.find_by_biller_transaction_id(
                biller_code,
                line.biller_transaction_id,
            )
            if snapshot is None:
                snapshot = await self.directory.find_by_reference(line.reference)
            if snapshot is None:
                differences.append(
                    Difference(
                        difference_type=MISSING_IN_PAYLINK,
                        payment_id=None,
                        biller_transaction_id=line.biller_transaction_id,
                        details=(
                            f"Settlement lists reference {line.reference} for "
                            f"amount {line.amount} but PayLink has no payment."
                        ),
                    )
                )
                continue

            line_matched_payment_ids.add(snapshot.payment_id)
            if snapshot.amount != line.amount:
                differences.append(
                    Difference(
                        difference_type=AMOUNT_MISMATCH,
                        payment_id=snapshot.payment_id,
                        biller_transaction_id=line.biller_transaction_id,
                        details=(
                            f"Settlement amount {line.amount} differs from PayLink "
                            f"amount {snapshot.amount}."
                        ),
                    )
                )
                continue

            if snapshot.state == STATE_COMPLETED:
                matched_count += 1
            elif snapshot.state == STATE_UNKNOWN:
                await self.resolver.confirm_unknown(
                    snapshot.payment_id,
                    line.biller_transaction_id,
                )
                matched_count += 1
            else:
                differences.append(
                    Difference(
                        difference_type=STATUS_MISMATCH,
                        payment_id=snapshot.payment_id,
                        biller_transaction_id=line.biller_transaction_id,
                        details=(
                            "Settlement lists a payment PayLink has in state "
                            f"{snapshot.state}."
                        ),
                    )
                )

        snapshots = await self.directory.list_for_day(biller_code, day)
        for snapshot in snapshots:
            if snapshot.payment_id in line_matched_payment_ids:
                continue
            if snapshot.state == STATE_COMPLETED:
                differences.append(
                    Difference(
                        difference_type=MISSING_IN_SETTLEMENT,
                        payment_id=snapshot.payment_id,
                        biller_transaction_id=snapshot.biller_transaction_id,
                        details=(
                            f"PayLink has completed reference {snapshot.reference}, "
                            "but the settlement file does not list it."
                        ),
                    )
                )
            elif snapshot.state == STATE_UNKNOWN:
                try:
                    await self.resolver.fail_unknown(
                        snapshot.payment_id,
                        "not listed in the settlement file",
                    )
                except NotImplementedError:
                    detail = "manual review: automatic fail is not available"
                else:
                    detail = (
                        f"Unknown payment {snapshot.reference} is not listed "
                        "in the settlement file."
                    )
                differences.append(
                    Difference(
                        difference_type=UNKNOWN_NOT_SETTLED,
                        payment_id=snapshot.payment_id,
                        biller_transaction_id=snapshot.biller_transaction_id,
                        details=detail,
                    )
                )

        report = ReconciliationReport(
            report_id=uuid4(),
            report_date=day,
            biller_code=biller_code,
            matched_count=matched_count,
            differences=tuple(differences),
        )
        await self.repository.save(report, lines, day)
        return report
