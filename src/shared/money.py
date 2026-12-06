from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, ClassVar

from pydantic import GetCoreSchemaHandler
from pydantic_core import CoreSchema, core_schema
from sqlalchemy import Numeric
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator


@dataclass(frozen=True, slots=True, eq=False)
class Money:
    """Immutable EGP amount stored as an exact Decimal.

    Negative values are allowed because ledger entries are signed.
    """

    amount: Decimal

    CURRENCY: ClassVar[str] = "EGP"
    DECIMAL_PLACES: ClassVar[int] = 2
    QUANT: ClassVar[Decimal] = Decimal("0.01")
    ZERO: ClassVar[Decimal] = Decimal("0.00")
    MAX_AMOUNT: ClassVar[Decimal] = Decimal("9999999999999999.99")
    MIN_AMOUNT: ClassVar[Decimal] = -MAX_AMOUNT

    def __post_init__(self) -> None:
        value = self.amount
        if isinstance(value, bool):
            raise TypeError("Money does not accept bool values")
        if isinstance(value, float):
            raise TypeError("Money does not accept float values; use str or Decimal")
        if isinstance(value, Money):
            value = value.amount
        elif isinstance(value, Decimal):
            pass
        elif isinstance(value, (int, str)):
            try:
                value = Decimal(value)
            except (InvalidOperation, ValueError) as exc:
                raise ValueError(f"Invalid money value: {self.amount!r}") from exc
        else:
            raise TypeError(f"Money does not accept {type(value).__name__} values")

        if not value.is_finite():
            raise ValueError("Money must be finite")
        try:
            quantized = value.quantize(self.QUANT, rounding=ROUND_HALF_UP)
        except InvalidOperation as exc:
            raise ValueError(f"Money amount is out of range: {value!r}") from exc
        if quantized == 0:
            quantized = self.ZERO
        if quantized < self.MIN_AMOUNT or quantized > self.MAX_AMOUNT:
            raise ValueError(f"Money amount is out of range: {value!r}")
        object.__setattr__(self, "amount", quantized)

    @classmethod
    def zero(cls) -> Money:
        return cls(cls.ZERO)

    @classmethod
    def from_piasters(cls, value: int) -> Money:
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError("piasters must be an int")
        return cls(Decimal(value).scaleb(-2))

    def to_decimal(self) -> Decimal:
        return self.amount

    def to_piasters(self) -> int:
        return int(self.amount * 100)

    @staticmethod
    def _coerce_decimal(value: object) -> Decimal | None:
        if isinstance(value, Money):
            return value.amount
        if isinstance(value, bool):
            return None
        if isinstance(value, Decimal):
            return value if value.is_finite() else None
        if isinstance(value, int):
            return Decimal(value)
        if isinstance(value, str):
            try:
                parsed = Decimal(value)
            except (InvalidOperation, ValueError):
                return None
            return parsed if parsed.is_finite() else None
        return None

    def __add__(self, other: object) -> Money:
        value = self._coerce_decimal(other)
        if value is None:
            return NotImplemented
        return Money(self.amount + value)

    def __radd__(self, other: object) -> Money:
        return self.__add__(other)

    def __sub__(self, other: object) -> Money:
        value = self._coerce_decimal(other)
        if value is None:
            return NotImplemented
        return Money(self.amount - value)

    def __rsub__(self, other: object) -> Money:
        value = self._coerce_decimal(other)
        if value is None:
            return NotImplemented
        return Money(value - self.amount)

    def __mul__(self, other: object) -> Money:
        if isinstance(other, Money):
            return NotImplemented
        value = self._coerce_decimal(other)
        if value is None:
            return NotImplemented
        return Money(self.amount * value)

    def __rmul__(self, other: object) -> Money:
        return self.__mul__(other)

    def __truediv__(self, other: object) -> Money | Decimal:
        if isinstance(other, Money):
            return self.amount / other.amount
        value = self._coerce_decimal(other)
        if value is None:
            return NotImplemented
        if value == 0:
            raise ZeroDivisionError("division by zero")
        return Money(self.amount / value)

    def __rtruediv__(self, other: object) -> Decimal:
        value = self._coerce_decimal(other)
        if value is None:
            return NotImplemented
        if self.amount == 0:
            raise ZeroDivisionError("division by zero")
        return value / self.amount

    def __neg__(self) -> Money:
        return Money(-self.amount)

    def __pos__(self) -> Money:
        return self

    def __abs__(self) -> Money:
        return Money(abs(self.amount))

    def __bool__(self) -> bool:
        return bool(self.amount)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Money):
            return self.amount == other.amount
        if isinstance(other, Decimal):
            return self.amount == other
        if isinstance(other, int) and not isinstance(other, bool):
            return self.amount == other
        return NotImplemented

    def __hash__(self) -> int:
        return hash(self.amount)

    def __lt__(self, other: object) -> bool:
        value = self._coerce_decimal(other)
        if value is None:
            return NotImplemented
        return self.amount < value

    def __le__(self, other: object) -> bool:
        value = self._coerce_decimal(other)
        if value is None:
            return NotImplemented
        return self.amount <= value

    def __gt__(self, other: object) -> bool:
        value = self._coerce_decimal(other)
        if value is None:
            return NotImplemented
        return self.amount > value

    def __ge__(self, other: object) -> bool:
        value = self._coerce_decimal(other)
        if value is None:
            return NotImplemented
        return self.amount >= value

    def __str__(self) -> str:
        return f"{self.amount:f}"

    def __repr__(self) -> str:
        return f"Money('{self}')"

    @classmethod
    def _validate(cls, value: object) -> Money:
        if isinstance(value, cls):
            return value
        try:
            return cls(value)  # type: ignore[arg-type]
        except TypeError as exc:
            raise ValueError(str(exc)) from exc

    @classmethod
    def __get_pydantic_core_schema__(
        cls,
        source_type: Any,
        handler: GetCoreSchemaHandler,
    ) -> CoreSchema:
        return core_schema.json_or_python_schema(
            json_schema=core_schema.no_info_after_validator_function(
                cls._validate,
                core_schema.union_schema(
                    [core_schema.str_schema(), core_schema.int_schema()]
                ),
            ),
            python_schema=core_schema.no_info_plain_validator_function(
                cls._validate
            ),
            serialization=core_schema.plain_serializer_function_ser_schema(
                str,
                return_schema=core_schema.str_schema(),
            ),
        )


class MoneyType(TypeDecorator[Money]):
    """SQLAlchemy type mapping Money to NUMERIC(18, 2)."""

    impl = Numeric(18, 2)
    cache_ok = True

    @property
    def python_type(self) -> type[Money]:
        return Money

    def process_bind_param(
        self,
        value: Money | Decimal | int | str | None,
        dialect: Dialect,
    ) -> Decimal | None:
        if value is None:
            return None
        return Money(value).amount

    def process_result_value(
        self,
        value: Decimal | None,
        dialect: Dialect,
    ) -> Money | None:
        if value is None:
            return None
        return Money(value)


__all__ = ["Money", "MoneyType"]
