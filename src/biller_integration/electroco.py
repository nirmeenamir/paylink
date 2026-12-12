from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

import httpx2 as httpx

from src.payment.ports.biller import (
    BillerCallback,
    BillerOutcome,
    BillerPaymentRequest,
    BillerResult,
    BillerUnavailableError,
    BillInquiryResult,
)
from src.shared.errors import BadRequestError, NotFoundError
from src.shared.money import Money

logger = logging.getLogger(__name__)
class _ElectroCoV1:
    """API v1: amounts are pound strings ("350.00"), no signature."""
    version = "v1"
    error_key = "error_code"

    def inquiry_body(self, meter_number: str) -> dict[str, Any]:
        return {"meter_number": meter_number}
    def payment_body(self, request: BillerPaymentRequest, meter_number: str) -> dict[str, Any]:
        return {
            "reference": request.reference,
            "meter_number": meter_number,
            "amount": str(request.amount),
        }

    def parse_inquiry(self, data: Mapping[str, Any]) -> BillInquiryResult:
        return BillInquiryResult(
            bill_amount=Money(data["amount_due"]),
            bill_reference=data["bill_id"],
            customer_name=data.get("customer_name"),
        )

    def payment_result(self, data: Mapping[str, Any]) -> BillerResult | None:
        """PAID or REFUSED. Anything else is not a clear answer (None)."""
        status = data.get("status")
        if status == "PAID":
            return BillerResult(
                outcome=BillerOutcome.CONFIRMED,
                biller_transaction_id=data.get("biller_transaction_id"),
            )
        if status == "REFUSED":
            return BillerResult(
                outcome=BillerOutcome.REFUSED,
                error_code=data.get(self.error_key),
            )
        return None
    def is_never_received(self, data: Mapping[str, Any]) -> bool:
        return data.get("status") == "NOT_FOUND"

_DIALECTS = {"v1": _ElectroCoV1}
class ElectroCoAdapter:
    code = "ELECTROCO"
    def __init__(
        self,
        base_url: str,
        *,
        api_version: str = "v1",
        timeout: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if api_version not in _DIALECTS:
            raise ValueError(f"Unsupported ElectroCo API version: {api_version}")
        self.base_url = base_url.rstrip("/")
        self.api_version = api_version
        self.timeout = timeout
        self.transport = transport
        self._dialect = _DIALECTS[api_version]()

    @property
    def api_url(self) -> str:
        return f"{self.base_url}/api/{self.api_version}"
    async def inquire_bill(self, fields: Mapping[str, str]) -> BillInquiryResult:
        meter_number = self._meter_number(fields)
        response = await self._send(
            "POST", "/bills/inquiry", self._dialect.inquiry_body(meter_number)
        )
        if response is None or response.status_code >= 500:
            raise BillerUnavailableError()
        data = self._json(response)
        if response.status_code == 404:
            raise NotFoundError(
                "Meter not found",
                code=self._error_code(data, "METER_NOT_FOUND"),
            )
        if response.status_code == 400:
            raise BadRequestError(
                "ElectroCo rejected the request",
                code=self._error_code(data, "INVALID_REQUEST"),
            )
        if response.status_code != 200:
            raise BillerUnavailableError()
        try:
            return self._dialect.parse_inquiry(data)
        except (KeyError, TypeError, ValueError) as exc:
            logger.warning("ElectroCo inquiry answer could not be read")
            raise BillerUnavailableError() from exc

    async def send_payment(self, request: BillerPaymentRequest) -> BillerResult:
        meter_number = self._meter_number(request.fields)
        response = await self._send(
            "POST", "/payments", self._dialect.payment_body(request, meter_number)
        )
        if response is None or response.status_code >= 500:
            return BillerResult(outcome=BillerOutcome.TIMEOUT)

        data = self._json(response)
        if response.status_code in (400, 404):
            return BillerResult(
                outcome=BillerOutcome.REFUSED,
                error_code=self._error_code(data, "REQUEST_REJECTED"),
            )
        if response.status_code != 200:
            return BillerResult(outcome=BillerOutcome.TIMEOUT)

        return self._dialect.payment_result(data) or BillerResult(
            outcome=BillerOutcome.TIMEOUT
        )

    async def query_payment(self, reference: str) -> BillerResult:
        response = await self._send("GET", f"/payments/{quote(reference, safe='')}")
        if response is None or response.status_code >= 500:
            return BillerResult(outcome=BillerOutcome.TIMEOUT)

        data = self._json(response)
        if response.status_code == 404 and self._dialect.is_never_received(data):
            return BillerResult(outcome=BillerOutcome.NOT_FOUND)
        if response.status_code != 200:
            return BillerResult(outcome=BillerOutcome.TIMEOUT)
        return self._dialect.payment_result(data) or BillerResult(
            outcome=BillerOutcome.TIMEOUT
        )

    def parse_callback(self, payload: Mapping[str, Any]) -> BillerCallback:
        raise NotImplementedError("ElectroCo does not support callbacks.")
    async def _send(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> httpx.Response | None:
        """Send one request. Returns None when there was no answer at all
        (timeout, connection problem)."""
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, transport=self.transport
            ) as client:
                return await client.request(method, f"{self.api_url}{path}", json=body)
        except httpx.TransportError as exc:
            logger.warning("ElectroCo did not answer %s %s: %s", method, path, type(exc).__name__)
            return None

    @staticmethod
    def _meter_number(fields: Mapping[str, str]) -> str:
        meter_number = fields.get("meter_number")
        if not meter_number:
            raise BadRequestError("meter_number is required", code="MISSING_FIELD")
        return meter_number
    @staticmethod
    def _json(response: httpx.Response) -> Mapping[str, Any]:
        try:
            data = response.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}
    def _error_code(self, data: Mapping[str, Any], default: str) -> str:
        return str(data.get(self._dialect.error_key) or default)
