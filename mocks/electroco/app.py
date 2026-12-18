import asyncio
import hashlib
import hmac
import json
import os
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from mocks.common.clock import Clock, utc_now
from mocks.common.control import build_control_router, down_response
from mocks.common.middleware import RequestLogMiddleware
from mocks.common.money import (
    format_pounds,
    parse_pounds,
    piasters_to_pounds,
    pounds_to_piasters,
)
from mocks.common.state import MockState, Mode, RecordedPayment
from mocks.electroco.fixtures import METERS, Meter

Sleep = Callable[[float], Awaitable[None]]
AmountParser = Callable[[object], Decimal | None]
AmountFormatter = Callable[[Decimal], str | int]
_TIMESTAMP_PATTERN = re.compile(r"-?[0-9]+\Z")
_SIGNATURE_PATTERN = re.compile(r"[0-9a-f]{64}\Z")


@dataclass(frozen=True)
class _Codec:
    meter_field: str
    reference_field: str
    amount_field: str
    inquiry_amount_field: str
    result_field: str
    transaction_id_field: str
    error_field: str
    parse_amount: AmountParser
    format_amount: AmountFormatter
    delay_before_inquiry_validation: bool

    def error(self, code: str) -> JSONResponse:
        return JSONResponse({self.error_field: code}, status_code=400)

    def inquiry_answer(self, meter: Meter) -> JSONResponse:
        return JSONResponse(
            {
                self.meter_field: meter.meter_number,
                "customer_name": meter.customer_name,
                "bill_id": meter.bill_id,
                self.inquiry_amount_field: self.format_amount(meter.amount_due),
                "currency": "EGP",
            }
        )

    def payment_answer(self, payment: RecordedPayment) -> JSONResponse:
        answer: dict[str, str | int | None] = {
            self.result_field: payment.final_result,
            self.reference_field: payment.reference,
        }
        if payment.final_result == "PAID":
            answer[self.transaction_id_field] = payment.biller_transaction_id
        else:
            answer[self.error_field] = payment.error_code
        return JSONResponse(answer)

    def missing_payment_answer(self, reference: str) -> JSONResponse:
        return JSONResponse(
            {self.result_field: "NOT_FOUND", self.reference_field: reference},
            status_code=404,
        )


def _parse_piasters(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return piasters_to_pounds(value)


_V1 = _Codec(
    meter_field="meter_number",
    reference_field="reference",
    amount_field="amount",
    inquiry_amount_field="amount_due",
    result_field="status",
    transaction_id_field="biller_transaction_id",
    error_field="error_code",
    parse_amount=parse_pounds,
    format_amount=format_pounds,
    delay_before_inquiry_validation=True,
)
_V2 = _Codec(
    meter_field="meter_no",
    reference_field="merchant_ref",
    amount_field="amount_piasters",
    inquiry_amount_field="amount_due_piasters",
    result_field="result",
    transaction_id_field="tx_id",
    error_field="error",
    parse_amount=_parse_piasters,
    format_amount=pounds_to_piasters,
    delay_before_inquiry_validation=False,
)


def create_app(
    *,
    clock: Clock = utc_now,
    sleep: Sleep = asyncio.sleep,
    v2_secret: str | None = None,
    check_timestamp: bool | None = None,
) -> FastAPI:
    secret = (
        v2_secret
        if v2_secret is not None
        else os.getenv("ELECTROCO_V2_SECRET", "change_me_dev_only")
    )
    timestamp_check = (
        check_timestamp
        if check_timestamp is not None
        else _timestamp_check_from_env()
    )
    state = MockState(
        biller_code="ELECTROCO",
        allowed_modes=frozenset(
            {
                Mode.normal,
                Mode.delay,
                Mode.drop_response,
                Mode.drop_request,
                Mode.refuse,
                Mode.down,
            }
        ),
        settled_results=frozenset({"PAID"}),
        clock=clock,
    )
    app = FastAPI()
    app.state.mock_state = state
    app.include_router(build_control_router(state, with_settlement=True))

    @app.post("/api/v1/bills/inquiry")
    async def v1_bill_inquiry(request: Request) -> Response:
        return await _inquiry(
            request=request,
            state=state,
            sleep=sleep,
            codec=_V1,
        )

    @app.post("/api/v2/bills/inquiry")
    async def v2_bill_inquiry(request: Request) -> Response:
        return await _inquiry(
            request=request,
            state=state,
            sleep=sleep,
            codec=_V2,
            secret=secret,
            check_timestamp=timestamp_check,
        )

    @app.post("/api/v1/payments")
    async def v1_create_payment(request: Request) -> Response:
        return await _create_payment(
            request=request,
            state=state,
            sleep=sleep,
            codec=_V1,
        )

    @app.post("/api/v2/payments")
    async def v2_create_payment(request: Request) -> Response:
        return await _create_payment(
            request=request,
            state=state,
            sleep=sleep,
            codec=_V2,
            secret=secret,
            check_timestamp=timestamp_check,
        )

    @app.get("/api/v1/payments/{reference}")
    async def v1_payment_status(reference: str) -> Response:
        return await _payment_status(
            reference=reference,
            request=None,
            state=state,
            sleep=sleep,
            codec=_V1,
        )

    @app.get("/api/v2/payments/{reference}")
    async def v2_payment_status(reference: str, request: Request) -> Response:
        return await _payment_status(
            reference=reference,
            request=request,
            state=state,
            sleep=sleep,
            codec=_V2,
            secret=secret,
            check_timestamp=timestamp_check,
        )

    app.add_middleware(
        RequestLogMiddleware,
        state=state,
        reference_extractor=_extract_reference,
    )
    return app


async def _inquiry(
    *,
    request: Request,
    state: MockState,
    sleep: Sleep,
    codec: _Codec,
    secret: str | None = None,
    check_timestamp: bool = True,
) -> Response:
    rejected = await _precheck(
        request, state, codec, secret=secret, check_timestamp=check_timestamp
    )
    if rejected is not None:
        return rejected

    delay_all = state.behavior.mode is Mode.delay and state.behavior.applies_to == "all"
    if delay_all and codec.delay_before_inquiry_validation:
        await sleep(state.behavior.delay_seconds)

    meter_number = _validate_inquiry(await _read_json(request), codec)
    if meter_number is None:
        return codec.error("INVALID_REQUEST")
    meter = METERS.get(meter_number)
    if meter is None:
        return _error_response(codec, "METER_NOT_FOUND", 404)

    if delay_all and not codec.delay_before_inquiry_validation:
        await sleep(state.behavior.delay_seconds)
    return codec.inquiry_answer(meter)


async def _create_payment(
    *,
    request: Request,
    state: MockState,
    sleep: Sleep,
    codec: _Codec,
    secret: str | None = None,
    check_timestamp: bool = True,
) -> Response:
    rejected = await _precheck(
        request, state, codec, secret=secret, check_timestamp=check_timestamp
    )
    if rejected is not None:
        return rejected

    payment_request = _validate_payment(await _read_json(request), codec)
    if payment_request is None:
        return codec.error("INVALID_REQUEST")
    reference, meter_number, amount = payment_request

    meter = METERS.get(meter_number)
    if meter is None:
        return _error_response(codec, "METER_NOT_FOUND", 404)

    existing = state.payments.get(reference)
    if existing is not None:
        return codec.payment_answer(existing)

    natural_result, natural_error = _natural_result(meter, amount)
    return await _handle_payment_mode(
        request=request,
        state=state,
        sleep=sleep,
        codec=codec,
        reference=reference,
        meter_number=meter_number,
        amount=amount,
        natural_result=natural_result,
        natural_error=natural_error,
    )


async def _payment_status(
    *,
    reference: str,
    request: Request | None,
    state: MockState,
    sleep: Sleep,
    codec: _Codec,
    secret: str | None = None,
    check_timestamp: bool = True,
) -> Response:
    if state.is_down():
        return down_response(codec.error_field)
    if request is not None:
        rejected = await _verify_v2_signature(
            request,
            secret=secret or "",
            check_timestamp=check_timestamp,
            clock=state.clock,
        )
        if rejected is not None:
            return rejected
    if state.behavior.mode is Mode.delay and state.behavior.applies_to == "all":
        await sleep(state.behavior.delay_seconds)

    payment = state.payments.get(reference)
    if payment is None:
        return codec.missing_payment_answer(reference)
    return codec.payment_answer(payment)


async def _precheck(
    request: Request,
    state: MockState,
    codec: _Codec,
    *,
    secret: str | None,
    check_timestamp: bool,
) -> Response | None:
    if state.is_down():
        return down_response(codec.error_field)
    if secret is not None:
        return await _verify_v2_signature(
            request,
            secret=secret,
            check_timestamp=check_timestamp,
            clock=state.clock,
        )
    return None


async def _verify_v2_signature(
    request: Request,
    *,
    secret: str,
    check_timestamp: bool,
    clock: Clock,
) -> JSONResponse | None:
    timestamp = request.headers.get("X-Timestamp")
    signature = request.headers.get("X-Signature")
    if (
        timestamp is None
        or _TIMESTAMP_PATTERN.fullmatch(timestamp) is None
        or signature is None
        or _SIGNATURE_PATTERN.fullmatch(signature) is None
    ):
        return JSONResponse({"error": "INVALID_SIGNATURE"}, status_code=401)

    body = await request.body()
    if request.method == "GET" and body:
        return JSONResponse({"error": "INVALID_SIGNATURE"}, status_code=401)
    signed_value = f"{timestamp}.".encode() + body
    expected = hmac.new(secret.encode(), signed_value, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return JSONResponse({"error": "INVALID_SIGNATURE"}, status_code=401)

    if check_timestamp:
        try:
            request_timestamp = int(timestamp)
        except ValueError:
            return JSONResponse({"error": "INVALID_SIGNATURE"}, status_code=401)
        if abs(clock().timestamp() - request_timestamp) > 300:
            return JSONResponse({"error": "TIMESTAMP_EXPIRED"}, status_code=401)
    return None


async def _read_json(request: Request) -> Any | None:
    raw_body = await request.body()
    try:
        return json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _validate_inquiry(payload: object, codec: _Codec) -> str | None:
    if not isinstance(payload, dict):
        return None
    meter_number = payload.get(codec.meter_field)
    return meter_number if isinstance(meter_number, str) else None


def _validate_payment(
    payload: object,
    codec: _Codec,
) -> tuple[str, str, Decimal] | None:
    if not isinstance(payload, dict):
        return None
    reference = payload.get(codec.reference_field)
    meter_number = payload.get(codec.meter_field)
    amount = codec.parse_amount(payload.get(codec.amount_field))
    if (
        not isinstance(reference, str)
        or not 1 <= len(reference) <= 64
        or not isinstance(meter_number, str)
        or amount is None
    ):
        return None
    return reference, meter_number, amount


def _error_response(codec: _Codec, code: str, status_code: int) -> JSONResponse:
    return JSONResponse({codec.error_field: code}, status_code=status_code)


def _natural_result(meter: Meter, amount: Decimal) -> tuple[str, str | None]:
    if meter.payment_refusal is not None:
        return "REFUSED", meter.payment_refusal
    if amount != meter.amount_due:
        return "REFUSED", "AMOUNT_MISMATCH"
    return "PAID", None


async def _handle_payment_mode(
    *,
    request: Request,
    state: MockState,
    sleep: Sleep,
    codec: _Codec,
    reference: str,
    meter_number: str,
    amount: Decimal,
    natural_result: str,
    natural_error: str | None,
) -> Response:
    mode = state.behavior.mode
    if mode is Mode.drop_request:
        request.state.no_answer = True
        await sleep(state.behavior.hang_seconds)
        return Response(status_code=504)

    if mode is Mode.drop_response:
        result = "PAID" if state.behavior.recorded_result == "paid" else "REFUSED"
        error_code = (
            None
            if result == "PAID"
            else state.behavior.error_code or "METER_SUSPENDED"
        )
        _record_payment(state, reference, meter_number, amount, result, error_code)
        request.state.no_answer = True
        await sleep(state.behavior.hang_seconds)
        return Response(status_code=504)

    if mode is Mode.refuse:
        result = "REFUSED"
        error_code = state.behavior.error_code or "METER_SUSPENDED"
    else:
        result = natural_result
        error_code = natural_error

    payment = _record_payment(state, reference, meter_number, amount, result, error_code)
    if mode is Mode.delay:
        await sleep(state.behavior.delay_seconds)
    return codec.payment_answer(payment)


def _record_payment(
    state: MockState,
    reference: str,
    meter_number: str,
    amount: Decimal,
    result: str,
    error_code: str | None,
) -> RecordedPayment:
    recorded_at = state.clock()
    payment = RecordedPayment(
        reference=reference,
        biller_transaction_id=state.next_id("EC-TX-") if result == "PAID" else None,
        amount=amount,
        final_result=result,
        error_code=error_code,
        recorded_at=recorded_at,
        final_at=recorded_at,
        details={"meter_number": meter_number},
    )
    state.payments[reference] = payment
    return payment


def _extract_reference(path: str, body: Any) -> str | None:
    if isinstance(body, dict):
        reference = body.get("reference", body.get("merchant_ref"))
        if isinstance(reference, str):
            return reference
    for prefix in ("/api/v1/payments/", "/api/v2/payments/"):
        if path.startswith(prefix):
            reference = path[len(prefix) :]
            if reference and "/" not in reference:
                return reference
    return None


def _timestamp_check_from_env() -> bool:
    value = os.getenv("ELECTROCO_V2_CHECK_TIMESTAMP", "true").lower()
    if value not in {"true", "false"}:
        raise ValueError("ELECTROCO_V2_CHECK_TIMESTAMP must be true or false")
    return value == "true"


app = create_app()
