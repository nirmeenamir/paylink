from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from .enums import PaymentStatus


@dataclass(frozen=True, slots=True)
class PaymentStatusHistory:
    id: UUID
    payment_id: UUID
    from_state: PaymentStatus
    to_state: PaymentStatus
    event: str
    created_at: datetime


__all__ = ["PaymentStatusHistory"]
