from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Subscriber:
    subscriber_code: str
    subscriber_name: str
    bill_number: str
    bill_amount: Decimal
    payment_refusal: str | None


SUBSCRIBERS: dict[str, Subscriber] = {
    "20000001": Subscriber(
        "20000001",
        "Test Subscriber One",
        "AQ-BILL-0001",
        Decimal("120.50"),
        None,
    ),
    "20000002": Subscriber(
        "20000002",
        "Test Subscriber Two",
        "AQ-BILL-0002",
        Decimal("90.00"),
        "4003",
    ),
}

RESULT_NAMES = {
    "0000": "OK",
    "4001": "SUBSCRIBER_NOT_FOUND",
    "4002": "AMOUNT_EXCEEDS_BILL",
    "4003": "BILL_ALREADY_PAID",
    "4004": "PAYMENT_REJECTED",
    "5000": "INTERNAL_ERROR",
}


def result_message(code: str) -> str:
    return RESULT_NAMES.get(code, "PAYMENT_REJECTED")
