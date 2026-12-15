from __future__ import annotations

from datetime import timedelta
from typing import Annotated, Any
from uuid import UUID

import jwt
from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.core.clock import SystemClock
from src.identity.models import UserRole
from src.shared.errors import ForbiddenError, UnauthorizedError

from .schema import TokenPayload


class AuthSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    secret_key: str = "change_me"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30


settings = AuthSettings()
password_hash = PasswordHash.recommended()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")
_clock = SystemClock()


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    try:
        return password_hash.verify(password, hashed_password)
    except UnknownHashError:
        return False


def create_token(user_id: UUID, user_role: UserRole | str) -> str:
    now = _clock.now()
    payload = TokenPayload(
        sub=str(user_id),
        role=str(user_role),
        iat=now,
        exp=now + timedelta(minutes=settings.access_token_expire_minutes),
    )
    return jwt.encode(vars(payload),
                      settings.secret_key,
                      algorithm=settings.algorithm)


def decode_token(token: str) -> dict[str, Any]:
    try:
        return jwt.decode(
            token,
            settings.secret_key,
            algorithms=settings.algorithm,
            options={"require": ["sub", "role", "exp", "iat"]}
        )
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedError(
            "Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
) -> str:
    return token


def get_current_admin(
    token: Annotated[str, Depends(oauth2_scheme)],
) -> UUID:
    payload = decode_token(token)
    if payload.get("role") != UserRole.ADMIN.value:
        raise ForbiddenError("Admin privileges required")
    try:
        return UUID(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise UnauthorizedError("Invalid token payload") from exc


__all__ = [
    "AuthSettings",
    "create_token",
    "decode_token",
    "get_current_admin",
    "hash_password",
    "oauth2_scheme",
    "verify_password",
    "get_current_user",
]
