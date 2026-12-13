"""Base class of the chain of responsibility."""

from __future__ import annotations

from abc import ABC, abstractmethod

from src.fraud.domain.models import FraudRequest, FraudResult


class FraudRule(ABC):
    """One check. If it passes, it hands the payment to the next rule."""

    def __init__(self) -> None:
        self._next: FraudRule | None = None

    def set_next(self, rule: FraudRule) -> FraudRule:
        self._next = rule
        return rule

    async def handle(self, request: FraudRequest) -> FraudResult:
        result = await self.evaluate(request)
        if not result.passed or self._next is None:
            return result
        return await self._next.handle(request)

    @abstractmethod
    async def evaluate(self, request: FraudRequest) -> FraudResult: ...
