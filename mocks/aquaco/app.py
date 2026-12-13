import asyncio
import os
import random
from collections.abc import Awaitable, Callable
from decimal import Decimal

from fastapi import FastAPI, Request
from fastapi.responses import Response

from mocks.aquaco.fixtures import SUBSCRIBERS, Subscriber, result_message
from mocks.aquaco.xml_io import build_response, extract_transaction_ref, parse_request
from mocks.common.clock import Clock, utc_now
from mocks.common.control import build_control_router, down_response
from mocks.common.middleware import RequestLogMiddleware
from mocks.common.money import format_pounds, parse_pounds
from mocks.common.state import MockState, Mode, RecordedPayment

Sleep = Callable[[float], Awaitable[None]]
RandomDelay = Callable[[], float]
_OPERATIONS = frozenset({"GetBillRequest", "PayBillRequest", "PaymentStatusRequest"})


def _random_normal_delay() -> float:
    return random.uniform(2.0, 4.0)


def create_app(
    *,
    clock: Clock = utc_now,
    sleep: Sleep = asyncio.sleep,
    random_delay: RandomDelay = _random_normal_delay,
    fast: bool | None = None,
) -> FastAPI:
    if fast is None:
        fast = os.getenv("AQUACO_FAST", "").lower() == "true"
    state = MockState(
        biller_code="AQUACO",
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
        default_normal_delay_seconds=0.0 if fast else None,
        clock=clock,
    )
    app = FastAPI()
    app.state.mock_state = state
    app.include_router(build_control_router(state, with_settlement=True))

    def normal_delay() -> float:
        if state.sticky.normal_delay_seconds is not None:
            return state.sticky.normal_delay_seconds
        return random_delay()

    async def wait(seconds: float) -> None:
        if seconds != 0:
            await sleep(seconds)

    @app.post("/soap/water")
    async def water(request: Request) -> Response:
        if state.is_down():
            return down_response("error_code")

        parsed = parse_request(await request.body())
        if parsed is None:
            return Response(status_code=400)
        operation, fields = parsed
        if operation not in _OPERATIONS:
            return Response(status_code=400)

        if operation == "GetBillRequest":
            subscriber_code = fields.get("SubscriberCode")
            if not subscriber_code:
                return Response(status_code=400)
            await _wait_for_read(state, normal_delay, wait)
            return _get_bill_response(SUBSCRIBERS.get(subscriber_code))

        if operation == "PaymentStatusRequest":
            reference = fields.get("TransactionRef")
            if not reference:
                return Response(status_code=400)
            await _wait_for_read(state, normal_delay, wait)
            payment = state.payments.get(reference)
            status = payment.final_result if payment is not None else "NOT_FOUND"
            elements = [
                ("ResultCode", "0000"),
                ("ResultMessage", "OK"),
                ("Status", status),
            ]
            if payment is not None and status == "PAID":
                elements.append(("AquaTransactionId", payment.biller_transaction_id or ""))
            return _xml_response(
                "PaymentStatusResponse",
                elements,
            )

        payment_request = _validate_payment(fields)
        if payment_request is None:
            return Response(status_code=400)
        subscriber_code, bill_number, amount, reference = payment_request

        subscriber = SUBSCRIBERS.get(subscriber_code)
        if subscriber is None:
            await wait(normal_delay())
            return _result_response("PayBillResponse", "4001")

        existing = state.payments.get(reference)
        if existing is not None:
            await wait(normal_delay())
            return _payment_response(existing)

        natural_result, natural_error = _natural_result(subscriber, amount)
        mode = state.behavior.mode
        if mode is Mode.drop_request:
            request.state.no_answer = True
            await wait(state.behavior.hang_seconds)
            return Response(status_code=504)

        if mode is Mode.drop_response:
            final_result = "PAID" if state.behavior.recorded_result == "paid" else "REFUSED"
            error_code = None if final_result == "PAID" else state.behavior.error_code or "4004"
            _record_payment(
                state,
                reference,
                subscriber_code,
                bill_number,
                amount,
                final_result,
                error_code,
            )
            request.state.no_answer = True
            await wait(state.behavior.hang_seconds)
            return Response(status_code=504)

        if mode is Mode.refuse:
            final_result = "REFUSED"
            error_code = state.behavior.error_code or "4004"
        else:
            final_result = natural_result
            error_code = natural_error

        payment = _record_payment(
            state,
            reference,
            subscriber_code,
            bill_number,
            amount,
            final_result,
            error_code,
        )
        if mode is Mode.delay:
            await wait(state.behavior.delay_seconds)
        else:
            await wait(normal_delay())
        return _payment_response(payment)

    app.add_middleware(
        RequestLogMiddleware,
        state=state,
        reference_extractor=lambda path, body: extract_transaction_ref(body),
    )
    return app


def _validate_payment(fields: dict[str, str]) -> tuple[str, str, Decimal, str] | None:
    subscriber_code = fields.get("SubscriberCode")
    bill_number = fields.get("BillNumber")
    amount = parse_pounds(fields.get("PaidAmount"))
    reference = fields.get("TransactionRef")
    if (
        not subscriber_code
        or bill_number is None
        or amount is None
        or reference is None
        or not 1 <= len(reference) <= 64
    ):
        return None
    return subscriber_code, bill_number, amount, reference


async def _wait_for_read(
    state: MockState,
    normal_delay: Callable[[], float],
    wait: Callable[[float], Awaitable[None]],
) -> None:
    if state.behavior.mode is Mode.delay and state.behavior.applies_to == "all":
        await wait(state.behavior.delay_seconds)
    else:
        await wait(normal_delay())


def _get_bill_response(subscriber: Subscriber | None) -> Response:
    if subscriber is None:
        return _result_response("GetBillResponse", "4001")
    return _xml_response(
        "GetBillResponse",
        [
            ("ResultCode", "0000"),
            ("ResultMessage", "OK"),
            ("SubscriberName", subscriber.subscriber_name),
            ("BillNumber", subscriber.bill_number),
            ("BillAmount", format_pounds(subscriber.bill_amount)),
        ],
    )


def _natural_result(subscriber: Subscriber, amount: Decimal) -> tuple[str, str | None]:
    if subscriber.payment_refusal is not None:
        return "REFUSED", subscriber.payment_refusal
    if amount > subscriber.bill_amount:
        return "REFUSED", "4002"
    return "PAID", None


def _record_payment(
    state: MockState,
    reference: str,
    subscriber_code: str,
    bill_number: str,
    amount: Decimal,
    final_result: str,
    error_code: str | None,
) -> RecordedPayment:
    recorded_at = state.clock()
    payment = RecordedPayment(
        reference=reference,
        biller_transaction_id=state.next_id("AQ-TX-") if final_result == "PAID" else None,
        amount=amount,
        final_result=final_result,
        error_code=error_code,
        recorded_at=recorded_at,
        final_at=recorded_at,
        details={"subscriber_code": subscriber_code, "bill_number": bill_number},
    )
    state.payments[reference] = payment
    return payment


def _result_response(operation_response: str, code: str) -> Response:
    return _xml_response(
        operation_response,
        [("ResultCode", code), ("ResultMessage", result_message(code))],
    )


def _payment_response(payment: RecordedPayment) -> Response:
    if payment.final_result == "PAID":
        return _xml_response(
            "PayBillResponse",
            [
                ("ResultCode", "0000"),
                ("ResultMessage", "OK"),
                ("AquaTransactionId", payment.biller_transaction_id or ""),
            ],
        )
    return _xml_response(
        "PayBillResponse",
        [
            ("ResultCode", payment.error_code or "4004"),
            ("ResultMessage", result_message(payment.error_code or "4004")),
        ],
    )


def _xml_response(operation_response: str, elements: list[tuple[str, str]]) -> Response:
    return Response(
        content=build_response(operation_response, elements),
        media_type="text/xml; charset=utf-8",
    )


app = create_app()
