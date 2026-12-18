from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from pydantic import EmailStr, TypeAdapter
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

import src.wallet as wallet
from src.core.clock import Clock, SystemClock
from src.shared.audit import AuditLogService
from src.shared.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)

from .models import User, UserRole, VerificationLevel
from .schema import ReadUser, Token, UserResponse
from .security import create_token, decode_token, hash_password, verify_password

_email = TypeAdapter(EmailStr)
_clock: Clock = SystemClock()


def _decode(token: str) -> dict[str, Any]:
    if not token:
        raise UnauthorizedError(
            "Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_token(token)


def _current_user_id(payload: dict[str, Any]) -> UUID:
    try:
        return UUID(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise UnauthorizedError("Invalid token payload") from exc


def _require_admin(payload: dict[str, Any]) -> None:
    if payload.get("role") != UserRole.ADMIN.value:
        raise ForbiddenError("Admin privileges required")


async def _load_user(session: AsyncSession, user_id: UUID) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise NotFoundError("User not found")
    return user


async def _admin_target(
    session: AsyncSession, user_id: UUID | None, token: str
) -> tuple[User, dict[str, Any]]:
    payload = _decode(token)
    _require_admin(payload)
    if user_id is None:
        raise ValueError("user_id is required")
    return await _load_user(session, user_id), payload


def _active_block(user: User, now: datetime) -> bool:
    if not user.is_blocked:
        return False
    until = user.blocked_until
    if until is not None and until.tzinfo is None:
        until = until.replace(tzinfo=UTC)
    return until is None or until > now


def _registration_conflict(exc: IntegrityError) -> ConflictError | None:
    original = exc.orig
    cause = getattr(original, "__cause__", None)
    constraint = (
        getattr(getattr(original, "diag", None), "constraint_name", None)
        or getattr(cause, "constraint_name", None)
    )
    message = str(original)
    table = User.__table__.name
    for field, label, code in (
        ("phone", "Phone number", "PHONE_NUMBER_EXISTS"),
    ):
        if constraint in {
            f"{table}_{field}_key",
            f"uq_{table}_{field}",
            f"ix_{table}_{field}",
        } or message == f"UNIQUE constraint failed: {table}.{field}":
            return ConflictError(
                f"{label} already exists",
                code=code,
                details={"field": field},
            )
    return None


async def register(
    session: AsyncSession,
    name: str,
    phone: str,
    email: EmailStr,
    password: str,
) -> tuple[Token, UserResponse]:
    for field, value in (
        ("name", name),
        ("phone", phone),
        ("email", email),
        ("password", password),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} is required")

    user = User(
        full_name=name.strip(),
        phone=phone.strip(),
        email=_email.validate_python(email),
        password_hash=hash_password(password),
    )
    session.add(user)
    try:
        await session.flush()
        await session.refresh(user)
        response = UserResponse.model_validate(user, from_attributes=True)
        token = Token(
            access_token=create_token(user.id, user.role),
            token_type="bearer",
        )
        await wallet.create_for_user(session, user.id)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        conflict = _registration_conflict(exc)
        if conflict is None:
            raise
        raise conflict from exc
    except Exception:
        await session.rollback()
        raise

    return token, response


async def login(
    session: AsyncSession,
    phone: str,
    password: str,
    *,
    clock: Clock = _clock,
) -> tuple[Token, UserResponse]:
    for field, value in (("phone", phone), ("password", password)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} is required")

    user = await session.scalar(
        select(User).where(User.phone == phone.strip())
    )
    if user is None or not verify_password(password, user.password_hash):
        raise UnauthorizedError("Invalid phone or password")

    now = clock.now()
    if user.is_blocked:
        if _active_block(user, now):
            raise UnauthorizedError("Account is blocked")
        user.is_blocked = False
        user.blocked_until = None
        await session.commit()

    token = Token(
        access_token=create_token(user.id, user.role),
        token_type="bearer",
    )
    return token, UserResponse.model_validate(user, from_attributes=True)


async def get_user_by_id(session: AsyncSession, user_id: UUID) -> ReadUser:
    user = await _load_user(session, user_id)
    return ReadUser.model_validate(user, from_attributes=True)


async def get_user(
    session: AsyncSession, user_id: UUID | None, *, token: str
) -> ReadUser:
    payload = _decode(token)
    if user_id is None:
        user_id = _current_user_id(payload)
    elif (
        payload.get("role") != UserRole.ADMIN.value
        and str(user_id) != payload.get("sub")
    ):
        raise ForbiddenError("You can only view your own account")

    user = await _load_user(session, user_id)
    return ReadUser.model_validate(user, from_attributes=True)


_UNSET = object()


async def block_user(
    session: AsyncSession,
    user_id: UUID | None,
    *,
    actor_id: UUID | None | object = _UNSET,
    reason: str,
    duration: timedelta | None = None,
    clock: Clock = _clock,
    token: str | None = None,
) -> UserResponse:
    resolved_actor_id: UUID | None
    if token is not None:
        if actor_id is not _UNSET:
            raise ValueError("Provide either actor_id or token, not both")
        payload = _decode(token)
        _require_admin(payload)
        resolved_actor_id = _current_user_id(payload)
    else:
        if actor_id is _UNSET:
            raise TypeError(
                "block_user() missing required keyword-only argument: 'actor_id'"
            )
        if actor_id is not None and not isinstance(actor_id, UUID):
            raise ValueError("actor_id must be a UUID or None")
        resolved_actor_id = actor_id

    if user_id is None:
        raise ValueError("user_id is required")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("reason is required")
    if len(reason) > 255:
        raise ValueError("reason must be at most 255 characters")
    if duration is not None and (
        not isinstance(duration, timedelta) or duration <= timedelta(0)
    ):
        raise ValueError("duration must be positive")
    if resolved_actor_id is None and duration is None:
        raise ValueError("Automated blocks must be temporary")

    user = await _load_user(session, user_id)
    now = clock.now()
    if _active_block(user, now):
        raise ConflictError("Account is already blocked")
    user.is_blocked = True
    user.blocked_until = None if duration is None else now + duration
    await AuditLogService(session).record(
        action="USER_BLOCKED",
        entity_type="User",
        entity_id=user.id,
        actor_id=resolved_actor_id,
        reason=reason,
    )
    await session.flush()
    return UserResponse.model_validate(user, from_attributes=True)


async def is_blocked(
    session: AsyncSession,
    user_id: UUID | None,
    *,
    clock: Clock = _clock,
) -> bool:
    if user_id is None:
        raise ValueError("user_id is required")
    user = await _load_user(session, user_id)
    return _active_block(user, clock.now())


async def unblock_user(
    session: AsyncSession,
    user_id: UUID | None,
    *,
    token: str,
    reason: str,
) -> UserResponse:
    user, payload = await _admin_target(session, user_id, token)
    if not user.is_blocked:
        raise ConflictError("Account is not blocked")
    user.is_blocked = False
    user.blocked_until = None
    await AuditLogService(session).record(
        action="USER_UNBLOCKED",
        entity_type="User",
        entity_id=user.id,
        actor_id=_current_user_id(payload),
        reason=reason,
    )
    await session.commit()
    return UserResponse.model_validate(user, from_attributes=True)


async def verify_user(
    session: AsyncSession, user_id: UUID | None, *, token: str
) -> UserResponse:
    user, _ = await _admin_target(session, user_id, token)
    if user.verification_level == VerificationLevel.VERIFIED:
        raise ConflictError("Account is already verified")
    user.verification_level = VerificationLevel.VERIFIED
    await session.commit()
    return UserResponse.model_validate(user, from_attributes=True)
