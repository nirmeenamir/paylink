"""Database fixture for the fraud adapter tests (in-memory SQLite, like identity)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from src.core.database import Base
from src.core.model_registry import load_models
from src.identity.models import User


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    load_models()
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncSession(bind=engine, expire_on_commit=False) as session:
            yield session
    finally:
        await engine.dispose()


async def add_user(session: AsyncSession, phone: str) -> User:
    """Insert a customer row directly (the adapter only needs the user to exist)."""
    user = User(
        id=uuid.uuid4(),
        full_name="Test Customer",
        phone=phone,
        email=f"{phone}@example.com",
        password_hash="not-a-real-hash",
    )
    session.add(user)
    await session.flush()
    return user
