from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from src.core.database import Base
from src.core.model_registry import load_models
from src.identity.schema import UserCreate 


# --------------------------------------------------------------------------
# User fixtures
# --------------------------------------------------------------------------


@pytest.fixture
def user_sample() -> UserCreate:
    return UserCreate(
        name="David Lynch",
        phone="101922",
        email="aroomtodream@gmail.com",
        password="FishInThePercolator",
    )


# --------------------------------------------------------------------------
# Database fixtures
# --------------------------------------------------------------------------


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
    )

    load_models()

    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with AsyncSession(
            bind=engine,
            expire_on_commit=False,
        ) as session:
            yield session

    finally:
        await engine.dispose()
