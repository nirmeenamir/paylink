"""FraudChain: runs the rules in order and stops at the first failure."""

from __future__ import annotations

from collections.abc import Sequence

from src.fraud.domain.models import FraudRequest, FraudResult
from src.fraud.domain.rule import FraudRule


class FraudChain:
    def __init__(self, rules: Sequence[FraudRule]) -> None:
        self._first: FraudRule | None = None
        previous: FraudRule | None = None
        for rule in rules:
            if previous is None:
                self._first = rule
            else:
                previous.set_next(rule)
            previous = rule

    async def check(self, request: FraudRequest) -> FraudResult:
        if self._first is None:
            return FraudResult.ok()
        return await self._first.handle(request)
