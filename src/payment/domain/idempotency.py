from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID


@dataclass(slots=True)
class IdempotencyRecord:
    id: UUID
    idempotency_key: str
    payment_id: UUID
    response_snapshot: dict[str, Any] | None


__all__ = ["IdempotencyRecord"]
