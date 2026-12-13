"""Data passed to and returned from the fraud checks."""

from __future__ import annotations

from dataclasses import dataclass

from src.shared.money import Money


@dataclass(frozen=True, slots=True)
class FraudRequest:
    """What the fraud rules need to know about the payment being checked."""

    user_id: str
    amount: Money
    verification_level: str


@dataclass(frozen=True, slots=True)
class FraudResult:
    """Answer of a fraud check: passed, or rejected with a code and a clear reason."""

    passed: bool = True
    reason: str | None = None
    code: str | None = None

    @classmethod
    def ok(cls) -> FraudResult:
        return cls(passed=True)

    @classmethod
    def rejected(cls, code: str, reason: str) -> FraudResult:
        return cls(passed=False, reason=reason, code=code)
