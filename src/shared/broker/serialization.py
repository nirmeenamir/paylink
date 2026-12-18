from __future__ import annotations

import json
from dataclasses import fields
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from src.payment.events import PaymentCompleted, PaymentEvent, PaymentFailed, PaymentUnknown
from src.shared.events import DomainEvent
from src.shared.money import Money

EVENT_TYPES: dict[str, type[PaymentEvent]] = {
    "PaymentCompleted": PaymentCompleted,
    "PaymentFailed": PaymentFailed,
    "PaymentUnknown": PaymentUnknown,
}


class DeserializationError(ValueError):
    """Raised when a broker message is not a supported valid event envelope."""


def _encode_value(value: Any) -> Any:
    if isinstance(value, Money):
        return str(value.amount)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if value is None or isinstance(value, str):
        return value
    raise TypeError(f"Unsupported event field type: {type(value).__name__}")


def serialize_event(event: DomainEvent) -> bytes:
    event_type = type(event).__name__
    if event_type not in EVENT_TYPES or not isinstance(event, EVENT_TYPES[event_type]):
        raise ValueError(f"Unsupported event type: {event_type}")
    if event.occurred_at.utcoffset() is None:
        raise ValueError("Event occurred_at must include a timezone")
    event_data = {
        item.name: _encode_value(getattr(event, item.name))
        for item in fields(event)
        if item.name not in {"event_id", "occurred_at"}
    }
    envelope = {
        "type": event_type,
        "event_id": str(event.event_id),
        "occurred_at": event.occurred_at.isoformat(),
        "data": event_data,
    }
    return json.dumps(envelope, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _require_string(value: Any, field_name: str) -> str:
    if not isinstance(value, str):
        raise DeserializationError(f"{field_name} must be a string")
    return value


def _parse_uuid(value: Any, field_name: str) -> UUID:
    try:
        return UUID(_require_string(value, field_name))
    except (ValueError, TypeError, AttributeError) as exc:
        raise DeserializationError(f"{field_name} must be a UUID") from exc


def _parse_datetime(value: Any) -> datetime:
    try:
        parsed = datetime.fromisoformat(_require_string(value, "occurred_at"))
    except (ValueError, TypeError) as exc:
        raise DeserializationError("occurred_at must be an ISO-8601 datetime") from exc
    if parsed.utcoffset() is None:
        raise DeserializationError("occurred_at must include a timezone")
    return parsed


def _parse_money(value: Any, field_name: str) -> Money:
    if not isinstance(value, str):
        raise DeserializationError(f"{field_name} must be a decimal string")
    try:
        return Money(Decimal(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise DeserializationError(f"{field_name} must be a valid amount") from exc


def deserialize_event(payload: bytes | str) -> PaymentEvent:
    try:
        raw = json.loads(payload)
    except (json.JSONDecodeError, UnicodeDecodeError, TypeError, RecursionError) as exc:
        raise DeserializationError("Message is not valid JSON") from exc

    if not isinstance(raw, dict):
        raise DeserializationError("Event envelope must be an object")
    event_type = raw.get("type")
    if not isinstance(event_type, str) or event_type not in EVENT_TYPES:
        raise DeserializationError(f"Unknown event type: {event_type!r}")
    if set(raw) != {"type", "event_id", "occurred_at", "data"}:
        raise DeserializationError("Event envelope has missing or unexpected fields")

    data = raw["data"]
    if not isinstance(data, dict):
        raise DeserializationError("Event data must be an object")
    event_class = EVENT_TYPES[event_type]
    required_fields = {
        item.name
        for item in fields(event_class)
        if item.name not in {"event_id", "occurred_at"}
    }
    if set(data) != required_fields:
        raise DeserializationError("Event data has missing or unexpected fields")

    try:
        values: dict[str, Any] = {
            "event_id": _parse_uuid(raw["event_id"], "event_id"),
            "occurred_at": _parse_datetime(raw["occurred_at"]),
            "payment_id": _parse_uuid(data["payment_id"], "payment_id"),
            "reference": _require_string(data["reference"], "reference"),
            "customer_id": _parse_uuid(data["customer_id"], "customer_id"),
            "customer_phone": _require_string(data["customer_phone"], "customer_phone"),
            "customer_email": data["customer_email"],
            "biller_code": _require_string(data["biller_code"], "biller_code"),
            "amount": _parse_money(data["amount"], "amount"),
            "fee_amount": _parse_money(data["fee_amount"], "fee_amount"),
            "total": _parse_money(data["total"], "total"),
        }
        if values["customer_email"] is not None and not isinstance(
            values["customer_email"], str
        ):
            raise DeserializationError("customer_email must be a string or null")
        if event_class is PaymentFailed:
            values["failure_reason"] = _require_string(
                data["failure_reason"],
                "failure_reason",
            )
        return event_class(**values)
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, DeserializationError):
            raise
        raise DeserializationError("Event fields are malformed") from exc


__all__ = ["DeserializationError", "deserialize_event", "serialize_event"]
