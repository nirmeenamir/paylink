from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.testclient import TestClient

from mocks.common.control import build_control_router, down_response
from mocks.common.middleware import RequestLogMiddleware
from mocks.common.money import parse_pounds
from mocks.common.state import MockState, Mode, RecordedPayment


class FixedClock:
    def __init__(self, current: datetime | None = None) -> None:
        self.current = current or datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
        self.set(self.current)

    def __call__(self) -> datetime:
        return self.current

    def set(self, current: datetime) -> None:
        if current.tzinfo is None or current.utcoffset() != timedelta(0):
            raise ValueError("FixedClock requires an aware UTC datetime")
        self.current = current.astimezone(UTC)


@pytest.fixture
def mock_app() -> Generator[tuple[TestClient, MockState, FixedClock], None, None]:
    clock = FixedClock()
    state = MockState(
        biller_code="TESTCO",
        allowed_modes=frozenset(
            {Mode.normal, Mode.refuse, Mode.down, Mode.drop_request}
        ),
        settled_results=frozenset({"PAID"}),
        clock=clock,
    )
    app = FastAPI()
    app.include_router(build_control_router(state, with_settlement=True))

    @app.post("/api/pay")
    async def pay(request: Request) -> Response:
        if state.is_down():
            return down_response()
        if state.behavior.mode is Mode.drop_request:
            request.state.no_answer = True
            return Response(status_code=504)

        body: Any = await request.json()
        reference = body["reference"]
        existing = state.payments.get(reference)
        if existing is not None:
            return JSONResponse({"status": existing.final_result})

        amount = parse_pounds(body["amount"])
        if amount is None:
            return JSONResponse({"error_code": "INVALID_REQUEST"}, status_code=400)
        now = state.clock()
        state.payments[reference] = RecordedPayment(
            reference=reference,
            biller_transaction_id=state.next_id("TEST-TX-"),
            amount=amount,
            final_result="PAID",
            error_code=None,
            recorded_at=now,
            final_at=now,
        )
        return JSONResponse({"status": "PAID"})

    def reference_extractor(path: str, body: Any) -> str | None:
        if isinstance(body, dict):
            reference = body.get("reference")
            return reference if isinstance(reference, str) else None
        return None

    app.add_middleware(
        RequestLogMiddleware,
        state=state,
        reference_extractor=reference_extractor,
    )
    client = TestClient(app)
    try:
        yield client, state, clock
    finally:
        client.close()
