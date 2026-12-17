

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from collections.abc import Callable, Mapping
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
    needs_secret = False

    def sign_headers(self, body: bytes, timestamp: int, secret: str | None) -> dict[str, str]:
        return {}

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


class _ElectroCoV2:
    """API v2: other field names, amounts as integer piasters, signed requests."""

    version = "v2"
    error_key = "error"
    needs_secret = True

    def inquiry_body(self, meter_number: str) -> dict[str, Any]:
        return {"meter_no": meter_number}

    def payment_body(self, request: BillerPaymentRequest, meter_number: str) -> dict[str, Any]:
        return {
            "merchant_ref": request.reference,
            "meter_no": meter_number,
            "amount_piasters": request.amount.to_piasters(),
        }

    def parse_inquiry(self, data: Mapping[str, Any]) -> BillInquiryResult:
        return BillInquiryResult(
            bill_amount=Money.from_piasters(data["amount_due_piasters"]),
            bill_reference=data["bill_id"],
            customer_name=data.get("customer_name"),
        )

    def payment_result(self, data: Mapping[str, Any]) -> BillerResult | None:
        """PAID or REFUSED. Anything else is not a clear answer (None)."""
        result = data.get("result")
        if result == "PAID":
            return BillerResult(
                outcome=BillerOutcome.CONFIRMED,
                biller_transaction_id=data.get("tx_id"),
            )
        if result == "REFUSED":
            return BillerResult(
                outcome=BillerOutcome.REFUSED,
                error_code=data.get(self.error_key),
            )
        return None

    def is_never_received(self, data: Mapping[str, Any]) -> bool:
        return data.get("result") == "NOT_FOUND"

    def sign_headers(self, body: bytes, timestamp: int, secret: str | None) -> dict[str, str]:
        """HMAC-SHA256 of "<timestamp>.<raw body>" (empty body for GET)."""
        message = f"{timestamp}.".encode() + body
        signature = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
        return {"X-Timestamp": str(timestamp), "X-Signature": signature}


_DIALECTS = {"v1": _ElectroCoV1, "v2": _ElectroCoV2}


class ElectroCoAdapter:
    code = "ELECTROCO"

    def __init__(
        self,
        base_url: str,
        *,
        api_version: str = "v1",
        timeout: float,
        secret: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if api_version not in _DIALECTS:
            raise ValueError(f"Unsupported ElectroCo API version: {api_version}")
        if _DIALECTS[api_version].needs_secret and not secret:
            raise ValueError(f"ElectroCo API {api_version} needs a secret to sign requests")
        self.base_url = base_url.rstrip("/")
        self.api_version = api_version
        self.timeout = timeout
        self.transport = transport
        self._secret = secret
        # Real system time on purpose: the signature timestamp is checked by
        # ElectroCo. Only unit tests pass a fixed clock.
        self._clock = clock
        self._dialect = _DIALECTS[api_version]()

    @property
    def api_url(self) -> str:
        return f"{self.base_url}/api/{self.api_version}"

    # --- port operations -------------------------------------------------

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
        if response.status_code in (400, 401, 404):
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
            # Not proof that the biller never got the payment (for example a
            # wrong URL): stay Unknown, never release the money on a guess.
            return BillerResult(outcome=BillerOutcome.TIMEOUT)

        return self._dialect.payment_result(data) or BillerResult(
            outcome=BillerOutcome.TIMEOUT
        )

    def parse_callback(self, payload: Mapping[str, Any]) -> BillerCallback:
        raise NotImplementedError("ElectroCo does not support callbacks.")

    # --- helpers -----------------------------------------------------------

    async def _send(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> httpx.Response | None:
        """Send one request. Returns None when there was no answer at all
        (timeout, connection problem)."""
        content = b"" if body is None else json.dumps(body, separators=(",", ":")).encode()
        headers = self._dialect.sign_headers(content, int(self._clock()), self._secret)
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, transport=self.transport
            ) as client:
                return await client.request(
                    method, f"{self.api_url}{path}", content=content, headers=headers
                )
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
