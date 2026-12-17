from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine


@pytest_asyncio.fixture
async def reconciliation_session(db_engine) -> AsyncIterator[AsyncSession]:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.fail("TEST_DATABASE_URL must point to the PostgreSQL integration database")
    if db_engine.dialect.name != "postgresql":
        pytest.fail("Reconciliation integration tests require PostgreSQL")

    engine = create_async_engine(database_url, pool_pre_ping=True)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            try:
                yield session
            finally:
                await session.rollback()
    finally:
        await engine.dispose()
