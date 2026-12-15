from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, Enum, ForeignKey, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from src.core.clock import SystemClock
from src.core.database import Base
from src.shared.money import Money, MoneyType

_clock = SystemClock()


class LedgerEntryType(StrEnum):
    TOPUP = "TOPUP"
    HOLD = "HOLD"
    HOLD_RELEASE = "HOLD_RELEASE"
    CHARGE = "CHARGE"
    FEE_INCOME = "FEE_INCOME"
    COMMISSION = "COMMISSION"
    REFUND = "REFUND"


class LedgerBucket(StrEnum):
    AVAILABLE = "AVAILABLE"
    HELD = "HELD"


class Wallet(Base):
    __tablename__ = "wallets"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id"), unique=True, nullable=False
    )
    currency: Mapped[str] = mapped_column(
        String(3), default="EGP", server_default="EGP", nullable=False
    )


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    wallet_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("wallets.id"), index=True, nullable=False
    )
    payment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, index=True, nullable=True
    )
    entry_type: Mapped[LedgerEntryType] = mapped_column(
        Enum(LedgerEntryType, name="ledger_entry_type"), nullable=False
    )
    bucket: Mapped[LedgerBucket] = mapped_column(
        Enum(LedgerBucket, name="ledger_bucket"), nullable=False
    )
    amount: Mapped[Money] = mapped_column(MoneyType(), nullable=False)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_clock.now,
        server_default=func.now(),
        nullable=False,
    )


__all__ = ["Wallet", "LedgerEntry", "LedgerEntryType", "LedgerBucket"]
