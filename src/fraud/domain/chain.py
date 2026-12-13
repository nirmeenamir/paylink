"""FraudChain: runs the rules in order and stops at the first failure."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import pairwise

from src.fraud.domain.models import FraudRequest, FraudResult
from src.fraud.domain.rule import FraudRule


class FraudChain:
    def __init__(self, rules: Sequence[FraudRule]) -> None:
        for current, following in pairwise(rules):
            current.set_next(following)
        self._first = rules[0] if rules else None

    async def check(self, request: FraudRequest) -> FraudResult:
        if self._first is None:
            return FraudResult.ok()
        return await self._first.handle(request)
