from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, DateTime, Enum, ForeignKey, String, Uuid, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.core.clock import SystemClock
from src.core.database import Base
from src.shared.money import Money, MoneyType

_clock = SystemClock()


class PaymentStatus(StrEnum):
    INITIATED = "INITIATED"
    FUNDS_HELD = "FUNDS_HELD"
    SENT_TO_BILLER = "SENT_TO_BILLER"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"
    REJECTED = "REJECTED"
    REFUNDED = "REFUNDED"


_payment_status = Enum(PaymentStatus, name="payment_status")


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    reference: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(
        String(128), unique=True, nullable=False
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id"), index=True, nullable=False
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id"), index=True, nullable=True
    )
    service_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("biller_services.id"), index=True, nullable=False
    )
    bill_reference: Mapped[str] = mapped_column(String(128), nullable=False)
    amount: Mapped[Money] = mapped_column(MoneyType(), nullable=False)
    fee_amount: Mapped[Money] = mapped_column(
        MoneyType(), default=Money.zero(), server_default=text("0"), nullable=False
    )
    total_amount: Mapped[Money] = mapped_column(MoneyType(), nullable=False)
    state: Mapped[PaymentStatus] = mapped_column(
        _payment_status,
        default=PaymentStatus.INITIATED,
        server_default=PaymentStatus.INITIATED.value,
        nullable=False,
    )
    biller_transaction_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    failure_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_clock.now,
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_clock.now,
        server_default=func.now(),
        onupdate=_clock.now,
        nullable=False,
    )


class PaymentStatusHistory(Base):
    __tablename__ = "payment_status_history"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    payment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("payments.id"), index=True, nullable=False
    )
    from_state: Mapped[PaymentStatus] = mapped_column(_payment_status, nullable=False)
    to_state: Mapped[PaymentStatus] = mapped_column(_payment_status, nullable=False)
    event: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_clock.now,
        server_default=func.now(),
        nullable=False,
    )


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    idempotency_key: Mapped[str] = mapped_column(
        String(128), unique=True, nullable=False
    )
    payment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("payments.id"), unique=True, nullable=False
    )
    response_snapshot: Mapped[dict[str, Any] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=True
    )


__all__ = [
    "IdempotencyRecord",
    "Payment",
    "PaymentStatus",
    "PaymentStatusHistory",
]
