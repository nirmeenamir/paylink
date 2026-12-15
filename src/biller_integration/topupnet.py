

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
    BillInquiryResult,
)
from src.shared.errors import BadRequestError

logger = logging.getLogger(__name__)


class TopUpNetAdapter:
    code = "TOPUPNET"

    def __init__(
        self,
        base_url: str,
        *,
        callback_url: str,
        timeout: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.callback_url = callback_url
        self.timeout = timeout
        self.transport = transport

    # --- port operations -------------------------------------------------

    async def inquire_bill(self, fields: Mapping[str, str]) -> BillInquiryResult:
        raise BadRequestError(
            "TopUpNet has no bill inquiry: the customer chooses the amount",
            code="INQUIRY_NOT_SUPPORTED",
        )

    async def send_payment(self, request: BillerPaymentRequest) -> BillerResult:
        phone_number = request.fields.get("phone_number")
        if not phone_number:
            raise BadRequestError("phone_number is required", code="MISSING_FIELD")

        response = await self._send(
            "POST",
            "/api/topup",
            {
                "reference": request.reference,
                "phone_number": phone_number,
                "amount": str(request.amount),
                "callback_url": self.callback_url,
            },
        )
        if response is None or response.status_code >= 500:
            return BillerResult(outcome=BillerOutcome.TIMEOUT)

        data = self._json(response)
        if response.status_code == 400:
            return BillerResult(
                outcome=BillerOutcome.REFUSED,
                error_code=str(data.get("error_code") or "REQUEST_REJECTED"),
            )
        if response.status_code in (200, 202) and data.get("status") == "ACCEPTED":
            return BillerResult(
                outcome=BillerOutcome.PENDING,
                biller_transaction_id=data.get("topupnet_id"),
            )
        
        return BillerResult(outcome=BillerOutcome.TIMEOUT)

    async def query_payment(self, reference: str) -> BillerResult:
        response = await self._send("GET", f"/api/topup/{quote(reference, safe='')}")
        if response is None or response.status_code >= 500:
            return BillerResult(outcome=BillerOutcome.TIMEOUT)

        data = self._json(response)
        if response.status_code == 404 and data.get("status") == "NOT_FOUND":
            return BillerResult(outcome=BillerOutcome.NOT_FOUND)
        if response.status_code != 200:
            # Not proof that TopUpNet never got it (for example a wrong URL):
            # stay Unknown, never release the money on a guess.
            return BillerResult(outcome=BillerOutcome.TIMEOUT)

        status = data.get("status")
        if status == "SUCCESS":
            return BillerResult(
                outcome=BillerOutcome.CONFIRMED,
                biller_transaction_id=data.get("topupnet_id"),
            )
        if status == "FAILED":
            return BillerResult(outcome=BillerOutcome.REFUSED)
        if status == "PENDING":
            return BillerResult(
                outcome=BillerOutcome.PENDING,
                biller_transaction_id=data.get("topupnet_id"),
            )
        return BillerResult(outcome=BillerOutcome.TIMEOUT)

    def parse_callback(self, payload: Mapping[str, Any]) -> BillerCallback:
        """Turn the callback body into a BillerCallback.

        This only reads the message. Ignoring a repeated callback is the job
        of Payment (hard case 6): reading the same body twice gives the same
        result.
        """
        reference = payload.get("reference")
        if not isinstance(reference, str) or not reference:
            raise BadRequestError("reference is required", code="INVALID_CALLBACK")

        status = payload.get("status")
        topupnet_id = payload.get("topupnet_id")
        biller_transaction_id = topupnet_id if isinstance(topupnet_id, str) else None

        if status == "SUCCESS":
            return BillerCallback(
                reference=reference,
                outcome=BillerOutcome.CONFIRMED,
                biller_transaction_id=biller_transaction_id,
            )
        if status == "FAILED":
            error_code = payload.get("error_code")
            return BillerCallback(
                reference=reference,
                outcome=BillerOutcome.REFUSED,
                biller_transaction_id=biller_transaction_id,
                error_code=error_code if isinstance(error_code, str) else None,
            )
        raise BadRequestError("status must be SUCCESS or FAILED", code="INVALID_CALLBACK")

    # --- helpers -----------------------------------------------------------

    async def _send(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> httpx.Response | None:
        """Send one request. Returns None when there was no answer at all
        (timeout, connection problem)."""
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, transport=self.transport
            ) as client:
                return await client.request(method, f"{self.base_url}{path}", json=body)
        except httpx.TransportError as exc:
            logger.warning("TopUpNet did not answer %s %s: %s", method, path, type(exc).__name__)
            return None

    @staticmethod
    def _json(response: httpx.Response) -> Mapping[str, Any]:
        try:
            data = response.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}