import json
import re
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from mocks.common.clock import parse_iso_utc
from mocks.common.money import parse_pounds
from mocks.common.settlement import build_settlement_csv
from mocks.common.state import (
    BehaviorUpdate,
    MockState,
    TamperAddLine,
    TamperRule,
)

_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_INVALID_REQUEST = {"error_code": "INVALID_REQUEST"}


def build_control_router(state: MockState, *, with_settlement: bool) -> APIRouter:
    router = APIRouter()

    @router.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @router.post("/_control/behavior")
    async def update_behavior(request: Request) -> JSONResponse:
        payload = await _read_json(request)
        if payload is None:
            return JSONResponse(_INVALID_REQUEST, status_code=400)
        try:
            update = BehaviorUpdate.model_validate(payload)
        except ValidationError:
            return JSONResponse(_INVALID_REQUEST, status_code=400)

        try:
            state.apply_behavior(update)
        except ValueError:
            return JSONResponse(
                {
                    "error_code": "INVALID_REQUEST",
                    "detail": "mode not supported by this mock",
                },
                status_code=400,
            )
        return JSONResponse({"status": "ok"})

    @router.post("/_control/reset")
    async def reset() -> dict[str, str]:
        state.reset()
        return {"status": "ok"}

    @router.get("/_control/requests")
    async def requests() -> list[dict[str, Any]]:
        return [entry.to_json() for entry in state.request_log]

    if with_settlement:

        @router.get("/_control/settlement")
        async def settlement(
            date_value: str | None = Query(default=None, alias="date"),
        ) -> Response:
            day = _parse_date(date_value)
            if day is None:
                return JSONResponse(_INVALID_REQUEST, status_code=400)
            return Response(
                content=build_settlement_csv(state, day),
                media_type="text/csv; charset=utf-8",
            )

        @router.post("/_control/settlement/tamper")
        async def tamper(request: Request) -> JSONResponse:
            payload = await _read_json(request)
            if not isinstance(payload, dict):
                return JSONResponse(_INVALID_REQUEST, status_code=400)
            rule = _parse_tamper_rule(payload)
            if rule is None:
                return JSONResponse(_INVALID_REQUEST, status_code=400)
            day = _parse_date(payload.get("date"))
            if day is None:
                return JSONResponse(_INVALID_REQUEST, status_code=400)
            state.tamper[day] = rule
            return JSONResponse({"status": "ok"})

        @router.delete("/_control/settlement/tamper")
        async def clear_tamper() -> dict[str, str]:
            state.tamper.clear()
            return {"status": "ok"}

    return router


def down_response(error_key: str = "error_code") -> JSONResponse:
    return JSONResponse({error_key: "SERVICE_UNAVAILABLE"}, status_code=503)


async def _read_json(request: Request) -> Any | None:
    raw_body = await request.body()
    try:
        return json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _parse_date(value: object) -> date | None:
    if not isinstance(value, str) or not _DATE_PATTERN.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _parse_tamper_rule(payload: dict[str, Any]) -> TamperRule | None:
    if set(payload).difference({"date", "add", "remove", "change_amount"}):
        return None

    add_value = payload.get("add", [])
    remove_value = payload.get("remove", [])
    change_amount_value = payload.get("change_amount", {})
    if not isinstance(add_value, list) or not isinstance(remove_value, list):
        return None
    if not isinstance(change_amount_value, dict):
        return None

    add_lines: list[TamperAddLine] = []
    for line in add_value:
        if not isinstance(line, dict) or set(line).difference(
            {"biller_transaction_id", "reference", "amount", "paid_at"}
        ):
            return None
        biller_transaction_id = line.get("biller_transaction_id")
        reference = line.get("reference")
        amount = parse_pounds(line.get("amount"))
        if not isinstance(biller_transaction_id, str) or not isinstance(reference, str):
            return None
        if amount is None:
            return None

        paid_at = None
        if "paid_at" in line:
            paid_at = parse_iso_utc(line["paid_at"])
            if paid_at is None:
                return None
        add_lines.append(
            TamperAddLine(
                biller_transaction_id=biller_transaction_id,
                reference=reference,
                amount=amount,
                paid_at=paid_at,
            )
        )

    if any(not isinstance(reference, str) for reference in remove_value):
        return None

    change_amount: dict[str, Decimal] = {}
    for reference, amount_value in change_amount_value.items():
        if not isinstance(reference, str):
            return None
        amount = parse_pounds(amount_value)
        if amount is None:
            return None
        change_amount[reference] = amount

    remove: list[str] = list(remove_value)
    return TamperRule(
        add=add_lines,
        remove=remove,
        change_amount=change_amount,
    )
