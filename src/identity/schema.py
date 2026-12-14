from datetime import datetime

from pydantic import (
    AliasChoices,
    BaseModel,
    EmailStr,
    ConfigDict,
    Field,
)

from .models import UserRole, VerificationLevel

from uuid import UUID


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
    id: int
    name: str
    phone: str
    email: EmailStr
    role: UserRole
    verification: VerificationLevel
    is_blocked: bool
    blocked_until: datetime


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


