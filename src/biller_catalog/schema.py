"""Request and answer shapes of the biller catalog API."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.shared.money import Money


class BillerCreate(BaseModel):
    code: str
    name: str
    protocol: str

class BillerUpdate(BaseModel):
    name: str | None = None
    protocol: str | None = None

class ReasonBody(BaseModel):
    reason: str = Field(min_length=1, max_length=255)

class FieldCreate(BaseModel):
    field_name: str
    field_label: str
    is_required: bool = True
    validation_pattern: str | None = None

class ServiceCreate(BaseModel):
    name: str
    min_amount: Money
    max_amount: Money
    has_inquiry: bool = True
    fields: list[FieldCreate] = Field(default_factory=list)

class ServiceUpdate(BaseModel):
    name: str | None = None
    min_amount: Money | None = None
    max_amount: Money | None = None

class BillerRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    name: str
    protocol: str
    is_active: bool

class FieldRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    field_name: str
    field_label: str
    is_required: bool
    validation_pattern: str | None

class ServiceRead(BaseModel):
    id: UUID
    biller_code: str
    name: str
    min_amount: Money
    max_amount: Money
    is_active: bool
    has_inquiry: bool
    fields: list[FieldRead]
