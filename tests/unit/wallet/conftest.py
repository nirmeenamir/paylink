from collections.abc import AsyncIterator, Awaitable, Callable

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from src.core.database import Base
from src.core.model_registry import load_models
from src.identity.models import User
from src.wallet.models import Wallet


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


@pytest.fixture
def make_user(db_session: AsyncSession) -> Callable[[], Awaitable[User]]:
    counter = 0

    async def _make() -> User:
        nonlocal counter
        counter += 1
        user = User(
            full_name=f"Wallet User {counter}",
            phone=f"0100000{counter:04d}",
            email=f"wallet-user-{counter}@example.org",
            password_hash="not-used",
        )
        db_session.add(user)
        await db_session.commit()
        await db_session.refresh(user)
        return user

    return _make


@pytest_asyncio.fixture
async def user(make_user) -> User:
    return await make_user()


@pytest_asyncio.fixture
async def wallet(db_session: AsyncSession, user: User) -> Wallet:
    wallet = Wallet(user_id=user.id)
    db_session.add(wallet)
    await db_session.commit()
    await db_session.refresh(wallet)
    return wallet
