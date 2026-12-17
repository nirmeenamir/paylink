"""NewCoAdapter: drill practice — a new biller adapter stub for Biller Integration.

A real adapter would translate NewCo's protocol inside this module only; the
rest of the system sees just the ``BillerAdapter`` port.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.payment.ports.biller import (
    BillerCallback,
    BillerPaymentRequest,
    BillerResult,
    BillInquiryResult,
)


class NewCoAdapter:
    code = "NEWCO"

    def __init__(self, base_url: str, *, timeout: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def inquire_bill(self, fields: Mapping[str, str]) -> BillInquiryResult:
        raise NotImplementedError("NewCoAdapter is a drill stub")

    async def send_payment(self, request: BillerPaymentRequest) -> BillerResult:
        raise NotImplementedError("NewCoAdapter is a drill stub")

    async def query_payment(self, reference: str) -> BillerResult:
        raise NotImplementedError("NewCoAdapter is a drill stub")

    def parse_callback(self, payload: Mapping[str, Any]) -> BillerCallback:
        raise NotImplementedError("NewCoAdapter is a drill stub")
