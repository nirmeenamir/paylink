from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture
def reconciliation_session(
    async_db_session: AsyncSession,
) -> AsyncSession:
    """Reuse the shared, isolated PostgreSQL async session."""
    return async_db_session
