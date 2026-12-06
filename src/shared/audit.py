from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.models import AuditLog


class AuditLogService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(
        self,
        *,
        action: str,
        entity_type: str,
        entity_id: uuid.UUID | None = None,
        actor_id: uuid.UUID | None = None,
        reason: str | None = None,
    ) -> AuditLog:
        _validate_required("action", action, 64)
        _validate_required("entity_type", entity_type, 64)
        if reason is not None and len(reason) > 255:
            raise ValueError("reason must be at most 255 characters")

        entry = AuditLog(
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            actor_id=actor_id,
            reason=reason,
        )
        self._session.add(entry)
        await self._session.flush()
        return entry


def _validate_required(name: str, value: str, max_length: int) -> None:
    if not value.strip():
        raise ValueError(f"{name} must not be empty")
    if len(value) > max_length:
        raise ValueError(f"{name} must be at most {max_length} characters")
