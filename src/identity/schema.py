from datetime import datetime

from pydantic import BaseModel, EmailStr

from .models import UserRole, VerificationLevel


class UserCreate(BaseModel):
    name: str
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
    id: int
    name: str
    email: EmailStr
    phone: str
