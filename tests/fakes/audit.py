"""Test-only spy for ``AuditLogService.record``.

The real audit service writes an append-only row in the caller's transaction.
This spy mirrors its keyword-only signature and records what would have been
written, without touching a database.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class AuditEntry:
    action: str
    entity_type: str
    entity_id: UUID | None = None
    actor_id: UUID | None = None
    reason: str | None = None


class RecordingAuditLog:
    def __init__(self) -> None:
        self.entries: list[AuditEntry] = []

    async def record(
        self,
        *,
        action: str,
        entity_type: str,
        entity_id: UUID | None = None,
        actor_id: UUID | None = None,
        reason: str | None = None,
    ) -> AuditEntry:
        entry = AuditEntry(
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            actor_id=actor_id,
            reason=reason,
        )
        self.entries.append(entry)
        return entry

    def reset(self) -> None:
        self.entries.clear()
