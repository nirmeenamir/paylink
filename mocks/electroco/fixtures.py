from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Meter:
    meter_number: str
    customer_name: str
    bill_id: str
    amount_due: Decimal
    payment_refusal: str | None


METERS: dict[str, Meter] = {
    "10000001": Meter(
        "10000001", "Test Customer One", "EC-BILL-0001", Decimal("350.00"), None
    ),
    "10000002": Meter(
        "10000002", "Test Customer Two", "EC-BILL-0002", Decimal("80.00"), None
    ),
    "10000003": Meter(
        "10000003",
        "Test Customer Three",
        "EC-BILL-0003",
        Decimal("200.00"),
        "METER_SUSPENDED",
    ),
    "10000004": Meter(
        "10000004", "Test Customer Four", "EC-BILL-0004", Decimal("6000.00"), None
    ),
    "10000005": Meter(
        "10000005", "Test Customer Five", "EC-BILL-0005", Decimal("10000.00"), None
    ),
    "10000006": Meter(
        "10000006", "Test Customer Six", "EC-BILL-0006", Decimal("10500.00"), None
    ),
    "10000007": Meter(
        "10000007", "Test Customer Seven", "EC-BILL-0007", Decimal("5.00"), None
    ),
    "10000008": Meter(
        "10000008", "Test Customer Eight", "EC-BILL-0008", Decimal("4.99"), None
    ),
    "10000009": Meter(
        "10000009", "Test Customer Nine", "EC-BILL-0009", Decimal("9000.00"), None
    ),
    "10000010": Meter(
        "10000010",
        "Test Customer Ten",
        "EC-BILL-0010",
        Decimal("150.00"),
        "BILL_ALREADY_PAID",
    ),
}
