from __future__ import annotations

from uuid import UUID

from pydantic import EmailStr, TypeAdapter
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.errors import ConflictError

from .models import User
from .schema import Token, UserResponse
from .security import create_token, hash_password

_email = TypeAdapter(EmailStr)


def _registration_conflict(exc: IntegrityError) -> ConflictError | None:
    # Match the actual unique constraint names in your Alembic baseline.
    original = exc.orig
    cause = getattr(original, "__cause__", None)
    constraint = (
        getattr(getattr(original, "diag", None), "constraint_name", None)
        or getattr(cause, "constraint_name", None)
    )
    # SQLite reports the column instead of the constraint name.
    message = str(original)
    table = User.__table__.name
    for field, label, code in (
        ("phone", "Phone number", "PHONE_NUMBER_EXISTS"),
        ("email", "Email", "EMAIL_EXISTS"),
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
    phone_number: str,
    email: EmailStr,
    password: str,
) -> tuple[Token, UserResponse]:
    for field, value in (
        ("name", name),
        ("phone_number", phone_number),
        ("email", email),
        ("password", password),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} is required")

    user = User(
        full_name=name.strip(),
        phone=phone_number.strip(),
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
    phone_number: str,
    password: str,
) -> tuple[Token, UserResponse]:
    raise NotImplementedError


async def get_user(
    session: AsyncSession, user_id: UUID, *, actor: User
) -> UserResponse:
    raise NotImplementedError


async def activate_user(
    session: AsyncSession, user_id: UUID, *, actor: User
) -> UserResponse:
    raise NotImplementedError


async def block_user(
    session: AsyncSession, user_id: UUID, *, actor: User
) -> UserResponse:
    raise NotImplementedError


async def unblock_user(
    session: AsyncSession, user_id: UUID, *, actor: User
) -> UserResponse:
    raise NotImplementedError


async def verify_user(
    session: AsyncSession, user_id: UUID, *, actor: User
) -> UserResponse:
    raise NotImplementedError
