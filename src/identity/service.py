from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.identity.models import User


async def register(
    session: AsyncSession,
    name: str,
    phone: str,
    email: str,
    password: str,
) -> User:
    raise NotImplementedError


async def login(
    session: AsyncSession,
    phone: str,
    password: str,
) -> str:
    raise NotImplementedError


async def get_user(
    session: AsyncSession,
    token: str,
    user_id: UUID,
) -> User:
    raise NotImplementedError


async def activate_user(
    session: AsyncSession,
    token: str,
    user_id: UUID,
) -> User:
    raise NotImplementedError


async def block_user(
    session: AsyncSession,
    token: str,
    user_id: UUID,
) -> User:
    raise NotImplementedError


async def unblock_user(
    session: AsyncSession,
    token: str,
    user_id: UUID,
) -> User:
    raise NotImplementedError


async def verify_user(
    session: AsyncSession,
    token: str,
    user_id: UUID,
) -> User:
    raise NotImplementedError
