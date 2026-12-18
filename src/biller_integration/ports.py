"""Ports Biller Integration needs from other modules (ADR-001).

The port lives in the module that calls it. Payment's public service is the
implementation of ``PaymentCallbackPort``.
"""

from __future__ import annotations

from typing import Any, Protocol

from src.payment.ports.biller import BillerResult


class PaymentCallbackPort(Protocol):
    """Hand one biller answer (from a callback) to Payment."""

    async def apply_biller_result(self, reference: str, result: BillerResult) -> Any: ...
