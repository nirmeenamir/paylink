"""Reusable payment test doubles for biller ports and fraud."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from src.fraud.domain.models import FraudRequest, FraudResult
from src.payment.ports.biller import (
    BillerAdapter,
    BillerCallback,
    BillerNotSupportedError,
    BillerOutcome,
    BillerPaymentRequest,
    BillerResult,
    BillInquiryResult,
)
from src.shared.money import Money


@dataclass(frozen=True, slots=True)
class BillerCall:
    operation: str
    payload: Any


class FakeBillerAdapter:
    """Scriptable in-memory adapter implementing the BillerAdapter port."""

    def __init__(
        self,
        code: str = "ELECTROCO",
        *,
        inquiry_result: BillInquiryResult | None = None,
        payment_results: Iterable[BillerResult] | None = None,
        query_results: Iterable[BillerResult] | None = None,
        callback: BillerCallback | None = None,
        error: Exception | None = None,
    ) -> None:
        self.code = code
        self.inquiry_result = inquiry_result or BillInquiryResult(
            bill_amount=Money("350.00"),
            bill_reference="BILL-0001",
            customer_name="Test Customer",
        )
        self._payment_results = list(payment_results or ())
        self._query_results = list(query_results or ())
        self._callback = callback
        self.error = error
        self.calls: list[BillerCall] = []

    async def inquire_bill(self, fields: Mapping[str, str]) -> BillInquiryResult:
        self.calls.append(BillerCall("inquire_bill", dict(fields)))
        if self.error is not None:
            raise self.error
        return self.inquiry_result

    async def send_payment(self, request: BillerPaymentRequest) -> BillerResult:
        self.calls.append(BillerCall("send_payment", request))
        if self.error is not None:
            raise self.error
        if self._payment_results:
            return self._payment_results.pop(0)
        return BillerResult(
            outcome=BillerOutcome.CONFIRMED,
            biller_transaction_id=f"{self.code}-TX-0001",
        )

    async def query_payment(self, reference: str) -> BillerResult:
        self.calls.append(BillerCall("query_payment", reference))
        if self.error is not None:
            raise self.error
        if self._query_results:
            return self._query_results.pop(0)
        return BillerResult(
            outcome=BillerOutcome.CONFIRMED,
            biller_transaction_id=f"{self.code}-TX-0001",
        )

    def parse_callback(self, payload: Mapping[str, Any]) -> BillerCallback:
        self.calls.append(BillerCall("parse_callback", dict(payload)))
        if self._callback is not None:
            return self._callback
        reference = str(payload.get("reference", ""))
        outcome = BillerOutcome.CONFIRMED if payload.get("status") == "SUCCESS" else (
            BillerOutcome.REFUSED
        )
        return BillerCallback(
            reference=reference,
            outcome=outcome,
            biller_transaction_id=payload.get("topupnet_id"),
            error_code=payload.get("error_code"),
        )


class FakeBillerProvider:
    """BillerAdapterProvider backed by an explicit adapter map."""

    def __init__(self, adapters: dict[str, BillerAdapter] | None = None) -> None:
        self.adapters: dict[str, BillerAdapter] = dict(adapters or {})

    def register(self, code: str, adapter: BillerAdapter) -> None:
        self.adapters[code] = adapter

    def get(self, code: str) -> BillerAdapter:
        try:
            return self.adapters[code]
        except KeyError as exc:
            raise BillerNotSupportedError(f"{code} is not supported") from exc


class ScriptedFraudChain:
    """Fraud chain returning queued results for service-level tests."""

    def __init__(
        self,
        *,
        result: FraudResult | None = None,
        results: Iterable[FraudResult] | None = None,
    ) -> None:
        self.result = result or FraudResult.ok()
        self._queued = list(results or ())
        self.checked: list[FraudRequest] = []

    async def check(self, request: FraudRequest) -> FraudResult:
        self.checked.append(request)
        if self._queued:
            return self._queued.pop(0)
        return self.result
