---
id: singleton
aliases: []
tags: []
---
id: singleton
aliases: []
tags: []
---
**Module:** Core Database (`src/core/database.py`)  
**Owner:** Abdallah

## Problem

Two customers can submit payments at the same time. Both requests need the same database
configuration, but each needs control over its own transaction. If one payment fails while
placing a hold, rolling it back must leave the other payment's work untouched.

Creating an engine for every request would give each request a separate connection pool.
Sharing one `AsyncSession` would introduce a different problem. Concurrent requests would
share mutable transaction state and could interfere with each other's commits and rollbacks.

PayLink applies the Singleton pattern at module level. The database module creates one
`engine` and one `AsyncSessionLocal` factory when Python first imports it. Subsequent imports
of the same module in that worker reuse both objects. Each call to the factory creates a
fresh session.

## Code before

The following example illustrates the design problem. It is a hypothetical implementation,
not a historical version of PayLink.

```python
async def get_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(
        get_database_settings().database_url,
        pool_pre_ping=True,
    )
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    try:
        async with factory() as session:
            yield session
    finally:
        await engine.dispose()
```

Here, each request creates and disposes of an engine. Even when two consecutive requests
use the same database, the second cannot reuse a connection returned to the first engine's
pool. Moving the engine and factory to module scope lets the pool outlive individual requests.

## AI refactoring prompt and answer

The existing implementation was reviewed using two questions.

> is this signleton pattern?

> isn't get_session() gets sessions from the pool of connections?

The review identified the shared engine and session factory as the module-level Singleton
implementation. It also clarified what the pool supplies. `get_session()` calls
`AsyncSessionLocal()` to create a session. When that session first needs to execute SQL,
it checks out a connection from the engine's pool. Committing or rolling back the transaction
normally returns the connection to the pool. The same session can then start another
transaction and check out a different connection.

The review clarified the existing design. It did not introduce a separate Singleton class
or change the database code.

## Critique (what was wrong, unnecessary or risky)

- **The scope is one worker.** Python caches the imported module in `sys.modules`. Each
  Uvicorn worker normally has its own engine and pool, so the database connection budget
  must account for all workers.
- **Uniqueness relies on convention.** Other modules can still call `create_async_engine()`.
  A second engine pointed at the same database would create another pool. Application code
  should reuse the shared factory unless it deliberately needs a separate engine.
- **Concurrent tasks need separate sessions.** Calling `AsyncSessionLocal()` creates a new
  session. If a request starts concurrent database tasks, each task needs its own session.
  Sharing the engine does not make one session safe to use concurrently.
- **The caller controls commits.** `get_session()` rolls back when an exception propagates
  through `yield` and closes the session on exit. A successful return does not commit pending
  writes. The service responsible for the transaction must commit them.
- **A shared engine does not prevent double spending.** Two independent sessions can still
  read the same available balance. Wallet writers must lock the wallet row before checking
  the balance and recording a hold.
- **Engine cleanup has a separate lifetime.** Closing a session releases its resources.
  The application should call `await engine.dispose()` at worker shutdown. The database
  module shown below does not show whether the application already does this.

## Final code

`src/core/database.py`

```python
from collections.abc import AsyncIterator

from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from src.core.config import get_database_settings

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


engine = create_async_engine(
    get_database_settings().database_url,
    pool_pre_ping=True,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    expire_on_commit=False,
    autoflush=False,
)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
```

### Where Singleton lives in the repository

| Location | Role |
|---|---|
| `src/core/config.py` | `get_database_settings()` supplies the database URL used to create the engine. |
| `src/core/database.py` — `engine` | Shared asynchronous engine that manages the worker's connection pool. |
| `src/core/database.py` — `AsyncSessionLocal` | Shared factory that creates independent sessions bound to the engine. |
| `src/core/database.py` — `get_session()` | FastAPI dependency that yields a session, handles rollback on exceptions and closes the session on exit. |
| `src/identity/dependency.py` — `SessionDB` | Dependency alias used by routes to receive a database session. |
| `src/payment/services/` | Payment services use the supplied session to coordinate wallet, payment and audit writes. |
