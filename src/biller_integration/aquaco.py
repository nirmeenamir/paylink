from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from typing import Any
from xml.sax.saxutils import escape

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
_SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
_AQUA_NS = "http://aquaco.example/water"
_OK = "0000"
_REFUSAL_NAMES = {
    "4001": "SUBSCRIBER_NOT_FOUND",
    "4002": "AMOUNT_EXCEEDS_BILL",
    "4003": "BILL_ALREADY_PAID",
    "4004": "PAYMENT_REJECTED",
}

class _UnreadableAnswer(Exception):
    """The answer is not the XML we expect."""

def _local(tag: str) -> str:
    """Element name without its namespace."""
    return tag.rsplit("}", 1)[-1]

def _envelope(operation: str, fields: Mapping[str, str]) -> bytes:
    inner = "".join(
        f"<aqua:{name}>{escape(value)}</aqua:{name}>" for name, value in fields.items()
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<soapenv:Envelope xmlns:soapenv="{_SOAP_NS}" xmlns:aqua="{_AQUA_NS}">'
        f"<soapenv:Body><aqua:{operation}>{inner}</aqua:{operation}></soapenv:Body>"
        "</soapenv:Envelope>"
    )
    return xml.encode("utf-8")

def _read(response: httpx.Response, element: str) -> dict[str, str]:
    """Return the children of the answer element as {name: text}."""
    content = response.content
    upper = content.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise _UnreadableAnswer
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise _UnreadableAnswer from exc
    for node in root.iter():
        if _local(node.tag) == element:
            return {_local(child.tag): (child.text or "").strip() for child in node}
    raise _UnreadableAnswer


class AquaCoAdapter:
    code = "AQUACO"

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.transport = transport

    @property
    def endpoint(self) -> str:
        return f"{self.base_url}/soap/water"

    async def inquire_bill(self, fields: Mapping[str, str]) -> BillInquiryResult:
        subscriber_code = self._required(fields, "subscriber_code")
        response = await self._call("GetBillRequest", {"SubscriberCode": subscriber_code})
        if response is None or response.status_code >= 500:
            raise BillerUnavailableError()
        if response.status_code == 400:
            raise BadRequestError("AquaCo rejected the request", code="INVALID_REQUEST")
        if response.status_code != 200:
            raise BillerUnavailableError()

        try:
            data = _read(response, "GetBillResponse")
            result_code = data.get("ResultCode")
            if result_code == "4001":
                raise NotFoundError("Subscriber not found", code="SUBSCRIBER_NOT_FOUND")
            if result_code != _OK:
                raise BillerUnavailableError()
            return BillInquiryResult(
                bill_amount=Money(data["BillAmount"]),
                bill_reference=data["BillNumber"],
                customer_name=data.get("SubscriberName") or None,
            )
        except (_UnreadableAnswer, KeyError, TypeError, ValueError) as exc:
            logger.warning("AquaCo inquiry answer could not be read")
            raise BillerUnavailableError() from exc

    async def send_payment(self, request: BillerPaymentRequest) -> BillerResult:
        subscriber_code = self._required(request.fields, "subscriber_code")
        if not request.bill_reference:
            raise BadRequestError("bill_reference is required", code="MISSING_FIELD")

        response = await self._call(
            "PayBillRequest",
            {
                "SubscriberCode": subscriber_code,
                "BillNumber": request.bill_reference,
                "PaidAmount": str(request.amount),
                "TransactionRef": request.reference,
            },
        )
        if response is None or response.status_code >= 500:
            return BillerResult(outcome=BillerOutcome.TIMEOUT)
        if response.status_code == 400:
            return BillerResult(outcome=BillerOutcome.REFUSED, error_code="INVALID_REQUEST")
        if response.status_code != 200:
            return BillerResult(outcome=BillerOutcome.TIMEOUT)

        try:
            data = _read(response, "PayBillResponse")
        except _UnreadableAnswer:
            logger.warning("AquaCo payment answer could not be read")
            return BillerResult(outcome=BillerOutcome.TIMEOUT)

        result_code = data.get("ResultCode")
        if result_code == _OK:
            return BillerResult(
                outcome=BillerOutcome.CONFIRMED,
                biller_transaction_id=data.get("AquaTransactionId") or None,
            )
        if result_code in _REFUSAL_NAMES:
            return BillerResult(
                outcome=BillerOutcome.REFUSED,
                error_code=_REFUSAL_NAMES[result_code],
            )
        return BillerResult(outcome=BillerOutcome.TIMEOUT)

    async def query_payment(self, reference: str) -> BillerResult:
        response = await self._call("PaymentStatusRequest", {"TransactionRef": reference})
        if response is None or response.status_code != 200:
            return BillerResult(outcome=BillerOutcome.TIMEOUT)

        try:
            data = _read(response, "PaymentStatusResponse")
        except _UnreadableAnswer:
            return BillerResult(outcome=BillerOutcome.TIMEOUT)

        if data.get("ResultCode") != _OK:
            return BillerResult(outcome=BillerOutcome.TIMEOUT)

        status = data.get("Status")
        if status == "PAID":
            return BillerResult(
                outcome=BillerOutcome.CONFIRMED,
                biller_transaction_id=data.get("AquaTransactionId") or None,
            )
        if status == "REFUSED":
            return BillerResult(outcome=BillerOutcome.REFUSED)
        if status == "NOT_FOUND":
            return BillerResult(outcome=BillerOutcome.NOT_FOUND)
        return BillerResult(outcome=BillerOutcome.TIMEOUT)
    def parse_callback(self, payload: Mapping[str, Any]) -> BillerCallback:
        raise NotImplementedError("AquaCo does not support callbacks.")

    async def _call(self, operation: str, fields: Mapping[str, str]) -> httpx.Response | None:
        """Send one SOAP request. Returns None when there was no answer at
        all (timeout, connection problem)."""
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, transport=self.transport
            ) as client:
                return await client.post(
                    self.endpoint,
                    content=_envelope(operation, fields),
                    headers={"Content-Type": "text/xml; charset=utf-8"},
                )
        except httpx.TransportError as exc:
            logger.warning("AquaCo did not answer %s: %s", operation, type(exc).__name__)
            return None

    @staticmethod
    def _required(fields: Mapping[str, str], name: str) -> str:
        value = fields.get(name)
        if not value:
            raise BadRequestError(f"{name} is required", code="MISSING_FIELD")
        return value
