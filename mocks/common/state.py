from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from mocks.common.clock import Clock, iso_utc, utc_now


class Mode(StrEnum):
    normal = "normal"
    delay = "delay"
    drop_response = "drop_response"
    drop_request = "drop_request"
    refuse = "refuse"
    down = "down"
    duplicate_callback = "duplicate_callback"


class BehaviorUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Mode
    delay_seconds: float | None = Field(default=None, gt=0)
    hang_seconds: float | None = Field(default=None, gt=0)
    recorded_result: Literal["paid", "refused"] | None = None
    error_code: str | None = None
    applies_to: Literal["payments", "all"] | None = None
    normal_delay_seconds: float | None = Field(default=None, ge=0)
    callback_delay_seconds: float | None = Field(default=None, ge=0)
    callback_result: Literal["success", "failed", "none"] | None = None

    @field_validator(
        "delay_seconds",
        "hang_seconds",
        "normal_delay_seconds",
        "callback_delay_seconds",
        mode="before",
    )
    @classmethod
    def _require_json_number(cls, value: object) -> object:
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float))
        ):
            raise ValueError("must be a number")
        return value


@dataclass
class Behavior:
    mode: Mode = Mode.normal
    delay_seconds: float = 12.0
    hang_seconds: float = 30.0
    recorded_result: str = "paid"
    error_code: str | None = None
    applies_to: str = "payments"


@dataclass
class StickySettings:
    normal_delay_seconds: float | None
    callback_delay_seconds: float = 3.0
    callback_result: str = "success"


@dataclass
class RecordedPayment:
    reference: str
    biller_transaction_id: str | None
    amount: Decimal
    final_result: str
    error_code: str | None
    recorded_at: datetime
    final_at: datetime
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class RequestLogEntry:
    received_at: datetime
    method: str
    path: str
    body: Any
    reference: str | None
    response_status: int | None

    def to_json(self) -> dict[str, Any]:
        return {
            "received_at": iso_utc(self.received_at),
            "method": self.method,
            "path": self.path,
            "body": self.body,
            "reference": self.reference,
            "response_status": self.response_status,
        }


@dataclass
class TamperAddLine:
    biller_transaction_id: str
    reference: str
    amount: Decimal
    paid_at: datetime | None


@dataclass
class TamperRule:
    add: list[TamperAddLine] = field(default_factory=list)
    remove: list[str] = field(default_factory=list)
    change_amount: dict[str, Decimal] = field(default_factory=dict)


class MockState:
    def __init__(
        self,
        *,
        biller_code: str | None,
        allowed_modes: frozenset[Mode],
        settled_results: frozenset[str],
        default_normal_delay_seconds: float | None = None,
        clock: Clock = utc_now,
    ) -> None:
        # Each mock runs as one uvicorn worker on one event loop, so no locking is needed.
        self.biller_code = biller_code
        self.allowed_modes = allowed_modes
        self.settled_results = settled_results
        self.default_normal_delay_seconds = default_normal_delay_seconds
        self.clock = clock
        self.behavior = Behavior()
        self.sticky = StickySettings(
            normal_delay_seconds=default_normal_delay_seconds,
        )
        self.payments: dict[str, RecordedPayment] = {}
        self.request_log: list[RequestLogEntry] = []
        self.tamper: dict[date, TamperRule] = {}
        self._counters: dict[str, int] = {}

    def apply_behavior(self, update: BehaviorUpdate) -> None:
        if update.mode not in self.allowed_modes:
            raise ValueError("mode not supported by this mock")

        self.behavior = Behavior(
            mode=update.mode,
            delay_seconds=(
                update.delay_seconds if update.delay_seconds is not None else 12.0
            ),
            hang_seconds=(
                update.hang_seconds if update.hang_seconds is not None else 30.0
            ),
            recorded_result=(
                update.recorded_result
                if update.recorded_result is not None
                else "paid"
            ),
            error_code=update.error_code,
            applies_to=(
                update.applies_to if update.applies_to is not None else "payments"
            ),
        )

        fields_set = update.model_fields_set
        if "normal_delay_seconds" in fields_set:
            self.sticky.normal_delay_seconds = update.normal_delay_seconds
        if "callback_delay_seconds" in fields_set:
            self.sticky.callback_delay_seconds = (
                update.callback_delay_seconds
                if update.callback_delay_seconds is not None
                else 3.0
            )
        if "callback_result" in fields_set:
            self.sticky.callback_result = update.callback_result or "success"

    def reset(self) -> None:
        self.behavior = Behavior()
        self.sticky = StickySettings(
            normal_delay_seconds=self.default_normal_delay_seconds,
        )
        self.payments.clear()
        self.request_log.clear()
        self.tamper.clear()

    def next_id(self, prefix: str) -> str:
        next_counter = self._counters.get(prefix, 0) + 1
        self._counters[prefix] = next_counter
        return f"{prefix}{next_counter:06d}"

    def is_down(self) -> bool:
        return self.behavior.mode is Mode.down
