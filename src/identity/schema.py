from datetime import datetime
from uuid import UUID

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
)

from .models import UserRole, VerificationLevel


class UserCreate(BaseModel):
    name: str = Field(validation_alias=AliasChoices("name", "full_name"))
    phone: str
    email: EmailStr
    password: str


class LoginRequest(BaseModel):
    phone: str
    password: str


class BlockRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=255)
    duration_minutes: int | None = Field(default=None, gt=0)

    @field_validator("reason")
    @classmethod
    def reason_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("reason must not be empty")
        return value


class ReadUser(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str = Field(validation_alias=AliasChoices("name", "full_name"))
    phone: str
    email: EmailStr
    role: UserRole
    verification: VerificationLevel = Field(
        validation_alias=AliasChoices("verification", "verification_level")
    )
    is_blocked: bool
    blocked_until: datetime | None


class Token(BaseModel):
    access_token: str
    token_type: str


class TokenPayload(BaseModel):
    sub: str
    role: str
    exp: datetime
    iat: datetime


class UserResponse(BaseModel):
    id: UUID
    name: str = Field(validation_alias=AliasChoices("name", "full_name"))
    email: EmailStr
    phone: str
    model_config = ConfigDict(from_attributes=True)


