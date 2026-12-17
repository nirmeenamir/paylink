"""Fraud's view of blocked accounts, backed by the Identity module.

Fraud owns no tables (ADR-003), so it asks Identity through Identity's public
functions: ``is_blocked`` and ``block_user``.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.clock import Clock, SystemClock
from src.identity import service as identity
from src.shared.errors import ConflictError

_MAX_REASON = 255  # the audit log keeps at most 255 characters


class _FixedClock:
    """A clock that always says the same moment (Identity reads the time from a clock)."""

    def __init__(self, moment: datetime) -> None:
        self._moment = moment

    def now(self) -> datetime:
        return self._moment


def _as_uuid(user_id: str) -> UUID:
    try:
        return UUID(user_id)
    except ValueError as exc:
        raise ValueError(f"user_id must be a UUID, got {user_id!r}") from exc


class IdentityAccountDirectory:
    """Implements the ``AccountDirectory`` port of the fraud rules."""

    def __init__(self, session: AsyncSession, clock: Clock | None = None) -> None:
        self._session = session
        self._clock = clock or SystemClock()

    async def is_blocked(self, user_id: str, at: datetime) -> bool:
        return await identity.is_blocked(self._session, _as_uuid(user_id), clock=_FixedClock(at))

    async def block_temporarily(self, user_id: str, until: datetime, reason: str) -> None:
        now = self._clock.now()
        if until <= now:
            return  # the block would already be over
        try:
            await identity.block_user(
                self._session,
                _as_uuid(user_id),
                actor_id=None,  # the system blocks it, not an admin
                reason=reason[:_MAX_REASON],
                duration=until - now,
                clock=_FixedClock(now),
            )
        except ConflictError:
            return  # already blocked: keep the first block
