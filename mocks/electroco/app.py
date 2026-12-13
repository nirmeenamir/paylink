import asyncio
import json
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from mocks.common.clock import Clock, utc_now
from mocks.common.control import build_control_router, down_response
from mocks.common.middleware import RequestLogMiddleware
from mocks.common.money import format_pounds, parse_pounds
from mocks.common.state import MockState, Mode, RecordedPayment
from mocks.electroco.fixtures import METERS, Meter

_INVALID_REQUEST = {"error_code": "INVALID_REQUEST"}
_METER_NOT_FOUND = {"error_code": "METER_NOT_FOUND"}
Sleep = Callable[[float], Awaitable[None]]


def create_app(
    *,
    clock: Clock = utc_now,
    sleep: Sleep = asyncio.sleep,
) -> FastAPI:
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
    async def bill_inquiry(request: Request) -> JSONResponse:
        if state.is_down():
            return down_response("error_code")
        if state.behavior.mode is Mode.delay and state.behavior.applies_to == "all":
            await sleep(state.behavior.delay_seconds)

        payload = await _read_json(request)
        meter_number = _validate_inquiry(payload)
        if meter_number is None:
            return JSONResponse(_INVALID_REQUEST, status_code=400)
        meter = METERS.get(meter_number)
        if meter is None:
            return JSONResponse(_METER_NOT_FOUND, status_code=404)
        return _inquiry_answer(meter)

    @app.post("/api/v1/payments")
    async def create_payment(request: Request) -> Response:
        if state.is_down():
            return down_response("error_code")

        payload = await _read_json(request)
        payment_request = _validate_payment(payload)
        if payment_request is None:
            return JSONResponse(_INVALID_REQUEST, status_code=400)
        reference, meter_number, amount = payment_request

        meter = METERS.get(meter_number)
        if meter is None:
            return JSONResponse(_METER_NOT_FOUND, status_code=404)

        existing = state.payments.get(reference)
        if existing is not None:
            return _payment_answer(existing)

        natural_result, natural_error = _natural_result(meter, amount)
        return await _handle_payment_mode(
            request=request,
            state=state,
            sleep=sleep,
            reference=reference,
            meter_number=meter_number,
            amount=amount,
            natural_result=natural_result,
            natural_error=natural_error,
        )

    @app.get("/api/v1/payments/{reference}")
    async def payment_status(reference: str) -> Response:
        if state.is_down():
            return down_response("error_code")
        if state.behavior.mode is Mode.delay and state.behavior.applies_to == "all":
            await sleep(state.behavior.delay_seconds)
        payment = state.payments.get(reference)
        if payment is None:
            return JSONResponse(
                {"status": "NOT_FOUND", "reference": reference},
                status_code=404,
            )
        return _payment_answer(payment)

    app.add_middleware(
        RequestLogMiddleware,
        state=state,
        reference_extractor=_extract_reference,
    )
    return app


async def _read_json(request: Request) -> Any | None:
    raw_body = await request.body()
    try:
        return json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _validate_inquiry(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return None
    meter_number = payload.get("meter_number")
    return meter_number if isinstance(meter_number, str) else None


def _validate_payment(payload: object) -> tuple[str, str, Decimal] | None:
    if not isinstance(payload, dict):
        return None
    reference = payload.get("reference")
    meter_number = payload.get("meter_number")
    amount = parse_pounds(payload.get("amount"))
    if (
        not isinstance(reference, str)
        or not 1 <= len(reference) <= 64
        or not isinstance(meter_number, str)
        or amount is None
    ):
        return None
    return reference, meter_number, amount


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
        _record_payment(
            state, reference, meter_number, amount, result, error_code
        )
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
    return _payment_answer(payment)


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


def _inquiry_answer(meter: Meter) -> JSONResponse:
    return JSONResponse(
        {
            "meter_number": meter.meter_number,
            "customer_name": meter.customer_name,
            "bill_id": meter.bill_id,
            "amount_due": format_pounds(meter.amount_due),
            "currency": "EGP",
        }
    )


def _payment_answer(payment: RecordedPayment) -> JSONResponse:
    if payment.final_result == "PAID":
        return JSONResponse(
            {
                "status": "PAID",
                "reference": payment.reference,
                "biller_transaction_id": payment.biller_transaction_id,
            }
        )
    return JSONResponse(
        {
            "status": "REFUSED",
            "reference": payment.reference,
            "error_code": payment.error_code,
        }
    )


def _extract_reference(path: str, body: Any) -> str | None:
    if isinstance(body, dict):
        reference = body.get("reference")
        if isinstance(reference, str):
            return reference
    prefix = "/api/v1/payments/"
    if path.startswith(prefix):
        reference = path[len(prefix) :]
        if reference and "/" not in reference:
            return reference
    return None


app = create_app()
