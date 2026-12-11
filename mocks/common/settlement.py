import csv
from datetime import UTC, date
from io import StringIO

from mocks.common.clock import iso_utc
from mocks.common.money import format_pounds
from mocks.common.state import MockState

HEADER = [
    "biller_code",
    "biller_transaction_id",
    "reference",
    "amount",
    "status",
    "paid_at",
]


def build_settlement_csv(state: MockState, day: date) -> str:
    now = state.clock().astimezone(UTC)
    rows: list[dict[str, str]] = []
    for payment in state.payments.values():
        final_at = payment.final_at.astimezone(UTC)
        if (
            payment.final_result not in state.settled_results
            or final_at > now
            or final_at.date() != day
        ):
            continue
        rows.append(
            {
                "biller_code": state.biller_code or "",
                "biller_transaction_id": payment.biller_transaction_id or "",
                "reference": payment.reference,
                "amount": format_pounds(payment.amount),
                "status": "PAID",
                "paid_at": iso_utc(final_at),
            }
        )

    tamper = state.tamper.get(day)
    if tamper is not None:
        removed = set(tamper.remove)
        rows = [row for row in rows if row["reference"] not in removed]
        for row in rows:
            changed_amount = tamper.change_amount.get(row["reference"])
            if changed_amount is not None:
                row["amount"] = format_pounds(changed_amount)
        for line in tamper.add:
            paid_at = (
                iso_utc(line.paid_at)
                if line.paid_at is not None
                else f"{day.isoformat()}T12:00:00Z"
            )
            rows.append(
                {
                    "biller_code": state.biller_code or "",
                    "biller_transaction_id": line.biller_transaction_id,
                    "reference": line.reference,
                    "amount": format_pounds(line.amount),
                    "status": "PAID",
                    "paid_at": paid_at,
                }
            )

    rows.sort(key=lambda row: (row["paid_at"], row["reference"]))
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=HEADER, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()
