import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from mocks.common.clock import Clock, iso_utc, utc_now
from mocks.common.control import build_control_router, down_response
from mocks.common.middleware import RequestLogMiddleware
from mocks.common.state import MockState, Mode

Sleep = Callable[[float], Awaitable[None]]
_INVALID_REQUEST = {"error_code": "INVALID_REQUEST"}


@dataclass
class SmsMessage:
    message_id: str
    to: str
    message: str
    reference: str | None
    received_at: datetime

    def to_json(self) -> dict[str, str | None]:
        return {
            "message_id": self.message_id,
            "to": self.to,
            "message": self.message,
            "reference": self.reference,
            "received_at": iso_utc(self.received_at),
        }


class SmsState(MockState):
    def __init__(self, *, clock: Clock = utc_now) -> None:
        super().__init__(
            biller_code=None,
            allowed_modes=frozenset({Mode.normal, Mode.delay, Mode.down}),
            settled_results=frozenset(),
            clock=clock,
        )
        self.messages: list[SmsMessage] = []

    def reset(self) -> None:
        super().reset()
        self.messages.clear()


def create_app(
    *,
    clock: Clock = utc_now,
    sleep: Sleep = asyncio.sleep,
) -> FastAPI:
    state = SmsState(clock=clock)
    app = FastAPI()
    app.state.mock_state = state
    app.include_router(build_control_router(state, with_settlement=False))

    @app.post("/sms/send")
    async def send_sms(request: Request) -> JSONResponse:
        if state.is_down():
            return down_response("error_code")

        payload = await _read_json(request)
        validated = _validate_message(payload)
        if validated is None:
            return JSONResponse(_INVALID_REQUEST, status_code=400)
        to, message, reference = validated

        sms_message = SmsMessage(
            message_id=state.next_id("SMS-"),
            to=to,
            message=message,
            reference=reference,
            received_at=state.clock(),
        )
        state.messages.append(sms_message)

        if state.behavior.mode is Mode.delay:
            await sleep(state.behavior.delay_seconds)

        return JSONResponse({"status": "SENT", "message_id": sms_message.message_id})

    @app.get("/sms/messages")
    async def messages() -> list[dict[str, str | None]]:
        return [message.to_json() for message in state.messages]

    app.add_middleware(
        RequestLogMiddleware,
        state=state,
        reference_extractor=_extract_reference,
        exclude_paths=frozenset({"/sms/messages"}),
    )
    return app


async def _read_json(request: Request) -> Any | None:
    raw_body = await request.body()
    try:
        return json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _validate_message(payload: object) -> tuple[str, str, str | None] | None:
    if not isinstance(payload, dict):
        return None

    to = payload.get("to")
    message = payload.get("message")
    reference = payload.get("reference")
    if not isinstance(to, str) or not to:
        return None
    if not isinstance(message, str) or not message:
        return None
    if reference is not None and (
        not isinstance(reference, str) or not 1 <= len(reference) <= 64
    ):
        return None
    return to, message, reference


def _extract_reference(path: str, body: Any) -> str | None:
    if isinstance(body, dict):
        reference = body.get("reference")
        if isinstance(reference, str):
            return reference
    return None


app = create_app()
