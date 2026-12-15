from datetime import datetime
from uuid import UUID

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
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
    reason: str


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


