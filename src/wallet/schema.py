from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.shared.money import Money

from .models import LedgerBucket, LedgerEntryType


class LedgerEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    wallet_id: UUID
    payment_id: UUID | None
    entry_type: LedgerEntryType
    bucket: LedgerBucket
    amount: Money
    description: str | None
    created_at: datetime


class WalletResponse(BaseModel):
    id: UUID
    user_id: UUID
    currency: str
    available_balance: Money
    held_balance: Money
    entries: list[LedgerEntryResponse]


class TopUpRequest(BaseModel):
    amount: Money
    description: str | None = Field(default=None, max_length=255)

    @field_validator("amount")
    @classmethod
    def amount_must_be_positive(cls, value: Money) -> Money:
        if value <= Money.zero():
            raise ValueError("amount must be positive")
        return value
