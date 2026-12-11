import re
from decimal import Decimal

DECIMAL_2DP = re.compile(r"^\d+\.\d{2}$")


def parse_pounds(value: object) -> Decimal | None:
    if not isinstance(value, str) or not DECIMAL_2DP.fullmatch(value):
        return None
    return Decimal(value)


def format_pounds(amount: Decimal) -> str:
    return f"{amount:.2f}"
