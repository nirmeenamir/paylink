from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from src.shared.money import Money

MAX_PATTERN_LENGTH = 200
_BILLER_CODE = re.compile(r"[A-Z][A-Z0-9_]{1,31}")


@dataclass(frozen=True, slots=True)
class Biller:
    code: str
    name: str
    protocol: str
    is_active: bool = True

    def __post_init__(self) -> None:
        if not _BILLER_CODE.fullmatch(self.code):
            raise ValueError(
                "biller code must be 2 to 32 characters: capital letters, digits "
                "and underscore, starting with a letter"
            )
        if not self.name.strip():
            raise ValueError("biller name must not be blank")


@dataclass(frozen=True, slots=True)
class BillerService:
    name: str
    min_amount: Money
    max_amount: Money
    is_active: bool = True
    has_inquiry: bool = True

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("service name must not be blank")
        if self.min_amount < 0:
            raise ValueError("min_amount must not be negative")
        if self.max_amount <= 0:
            raise ValueError("max_amount must be above zero")
        if self.min_amount > self.max_amount:
            raise ValueError("min_amount must not be above max_amount")

    def accepts(self, amount: Money) -> bool:
        """True when the amount is inside the allowed range (edges included)."""
        return self.min_amount <= amount <= self.max_amount

    def is_payable(self, biller: Biller) -> bool:
        """A service can be paid only when both it and its biller are active."""
        return biller.is_active and self.is_active


@dataclass(frozen=True, slots=True)
class ServiceField:
    field_name: str
    field_label: str
    is_required: bool = True
    validation_pattern: str | None = None

    def __post_init__(self) -> None:
        if not self.field_name.strip() or not self.field_label.strip():
            raise ValueError("field name and label must not be blank")
        if self.validation_pattern is not None:
            if len(self.validation_pattern) > MAX_PATTERN_LENGTH:
                raise ValueError(f"validation pattern is longer than {MAX_PATTERN_LENGTH}")
            try:
                re.compile(self.validation_pattern)
            except re.error as exc:
                raise ValueError(f"invalid validation pattern: {exc}") from exc

    def validate(self, value: str) -> bool:
        """True when the value is acceptable for this field.

        The value must not be blank. When the field has a pattern, the whole
        value must match it.
        """
        if not value.strip():
            return False
        if self.validation_pattern is None:
            return True
        return re.fullmatch(self.validation_pattern, value) is not None


@dataclass(frozen=True, slots=True)
class FieldProblem:
    field_name: str
    code: str  # MISSING_FIELD or INVALID_FIELD


def check_fields(
    fields: Sequence[ServiceField], values: Mapping[str, str]
) -> list[FieldProblem]:
    """Check what the customer typed against the fields of the service.

    Returns one problem per field that is missing or invalid, in the order of
    the service's fields. Values for fields the service does not define are
    ignored.
    """
    problems: list[FieldProblem] = []
    for field in fields:
        value = values.get(field.field_name)
        if value is None or not value.strip():
            if field.is_required:
                problems.append(FieldProblem(field.field_name, "MISSING_FIELD"))
            continue
        if not field.validate(value):
            problems.append(FieldProblem(field.field_name, "INVALID_FIELD"))
    return problems
