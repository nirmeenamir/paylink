import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from datetime import timedelta
from decimal import Decimal
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from mocks.common.clock import Clock, iso_utc, utc_now
from mocks.common.control import build_control_router, down_response
from mocks.common.middleware import RequestLogMiddleware
from mocks.common.money import parse_pounds
from mocks.common.state import MockState, Mode, RecordedPayment
from mocks.topupnet.callbacks import CallbackJob, CallbackScheduler, CallbackSender

Sleep = Callable[[float], Awaitable[None]]
_INVALID_REQUEST = {"error_code": "INVALID_REQUEST"}
_PHONE_PATTERN = re.compile(r"01[0125][0-9]{8}")


def create_app(
    *,
    clock: Clock = utc_now,
    sleep: Sleep = asyncio.sleep,
    scheduler: CallbackScheduler | None = None,
) -> FastAPI:
    state = MockState(
        biller_code="TOPUPNET",
        allowed_modes=frozenset(
            {
                Mode.normal,
                Mode.delay,
                Mode.drop_response,
                Mode.drop_request,
                Mode.refuse,
                Mode.down,
                Mode.duplicate_callback,
            }
        ),
        settled_results=frozenset({"SUCCESS"}),
        clock=clock,
    )
    callback_scheduler = scheduler if scheduler is not None else CallbackSender(sleep=sleep)
    app = FastAPI()
    app.state.mock_state = state
    app.include_router(build_control_router(state, with_settlement=True))

    @app.post("/api/topup")
    async def create_topup(request: Request) -> Response:
        if state.is_down():
            return down_response("error_code")

        payload = await _read_json(request)
        validated = _validate_topup(payload)
        if validated is None:
            return JSONResponse(_INVALID_REQUEST, status_code=400)
        reference, phone_number, amount, callback_url = validated

        if _PHONE_PATTERN.fullmatch(phone_number) is None:
            return JSONResponse({"error_code": "INVALID_PHONE"}, status_code=400)

        existing = state.payments.get(reference)
        if existing is not None:
            return _accepted_answer(existing)

        mode = state.behavior.mode
        if mode is Mode.refuse:
            return JSONResponse(
                {"error_code": state.behavior.error_code or "OPERATOR_REJECTED"},
                status_code=400,
            )
        if mode is Mode.drop_request:
            request.state.no_answer = True
            await sleep(state.behavior.hang_seconds)
            return Response(status_code=504)

        payment, result_setting = _record_topup(
            state=state,
            reference=reference,
            phone_number=phone_number,
            amount=amount,
            callback_url=callback_url,
        )
        if result_setting != "none":
            callback_scheduler.schedule(
                _callback_job(payment, callback_url, result_setting, mode)
            )

        if mode is Mode.drop_response:
            request.state.no_answer = True
            await sleep(state.behavior.hang_seconds)
            return Response(status_code=504)
        if mode is Mode.delay:
            await sleep(state.behavior.delay_seconds)
        return _accepted_answer(payment)

    @app.get("/api/topup/{reference}")
    async def topup_status(reference: str) -> Response:
        if state.is_down():
            return down_response("error_code")
        if state.behavior.mode is Mode.delay and state.behavior.applies_to == "all":
            await sleep(state.behavior.delay_seconds)

        payment = state.payments.get(reference)
        if payment is None:
            return JSONResponse({"status": "NOT_FOUND"}, status_code=404)
        status = "PENDING" if state.clock() < payment.final_at else payment.final_result
        return JSONResponse(
            {
                "status": status,
                "reference": payment.reference,
                "topupnet_id": payment.biller_transaction_id,
            }
        )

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


def _validate_topup(
    payload: object,
) -> tuple[str, str, Decimal, str] | None:
    if not isinstance(payload, dict):
        return None
    reference = payload.get("reference")
    phone_number = payload.get("phone_number")
    amount = parse_pounds(payload.get("amount"))
    callback_url = payload.get("callback_url")
    if (
        not isinstance(reference, str)
        or not 1 <= len(reference) <= 64
        or not isinstance(phone_number, str)
        or amount is None
        or amount <= 0
        or not isinstance(callback_url, str)
        or not callback_url.startswith(("http://", "https://"))
    ):
        return None
    return reference, phone_number, amount, callback_url


def _record_topup(
    *,
    state: MockState,
    reference: str,
    phone_number: str,
    amount: Decimal,
    callback_url: str,
) -> tuple[RecordedPayment, str]:
    topupnet_id = state.next_id("TN-")
    now = state.clock()
    delay = state.sticky.callback_delay_seconds
    result_setting = state.sticky.callback_result
    final_result = "FAILED" if result_setting == "failed" else "SUCCESS"
    payment = RecordedPayment(
        reference=reference,
        biller_transaction_id=topupnet_id,
        amount=amount,
        final_result=final_result,
        error_code="OPERATOR_REJECTED" if final_result == "FAILED" else None,
        recorded_at=now,
        final_at=now + timedelta(seconds=delay),
        details={
            "phone_number": phone_number,
            "callback_url": callback_url,
            "callback_result": result_setting,
        },
    )
    state.payments[reference] = payment
    return payment, result_setting


def _callback_job(
    payment: RecordedPayment,
    callback_url: str,
    result_setting: str,
    mode: Mode,
) -> CallbackJob:
    topupnet_id = payment.biller_transaction_id
    if topupnet_id is None:
        raise RuntimeError("Recorded TopUpNet payment is missing its transaction ID")
    payload = {
        "reference": payment.reference,
        "topupnet_id": topupnet_id,
        "status": payment.final_result,
        "timestamp": iso_utc(payment.final_at),
    }
    if result_setting == "failed":
        payload["error_code"] = "OPERATOR_REJECTED"
    return CallbackJob(
        url=callback_url,
        payload=payload,
        delay_seconds=(payment.final_at - payment.recorded_at).total_seconds(),
        copies=2 if mode is Mode.duplicate_callback else 1,
    )


def _accepted_answer(payment: RecordedPayment) -> JSONResponse:
    return JSONResponse(
        {
            "status": "ACCEPTED",
            "reference": payment.reference,
            "topupnet_id": payment.biller_transaction_id,
        },
        status_code=202,
    )


def _extract_reference(path: str, body: Any) -> str | None:
    if isinstance(body, dict):
        reference = body.get("reference")
        if isinstance(reference, str):
            return reference
    prefix = "/api/topup/"
    if path.startswith(prefix):
        reference = path[len(prefix) :]
        if reference and "/" not in reference:
            return reference
    return None


app = create_app()
