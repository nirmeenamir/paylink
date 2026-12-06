"""Test-only stub for ``FraudChain.check``.

``FraudChain`` is a chain of responsibility (daily limit, velocity, blocked
account). The real implementation does not exist yet, so this stub returns a
configured result or a queued sequence of results and records each payment it
was asked to check.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class FraudResult:
    passed: bool = True
    reason: str | None = None


class StubFraudChain:
    def __init__(
        self,
        *,
        result: FraudResult | None = None,
        results: Iterable[FraudResult] | None = None,
    ) -> None:
        self.result = result or FraudResult()
        self._queued = list(results or ())
        self.checked: list[Any] = []

    async def check(self, payment: Any) -> FraudResult:
        self.checked.append(payment)
        if self._queued:
            return self._queued.pop(0)
        return self.result
