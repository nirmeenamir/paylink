from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.core.database import Base
from src.core.model_registry import load_models
from src.shared.audit import AuditLogService
from src.shared.models import AuditLog

pytestmark = pytest.mark.unit


class FakeAsyncSession:
    def __init__(self) -> None:
        self.added: list[AuditLog] = []
        self.flush_count = 0
        self.commit_count = 0

    def add(self, instance: AuditLog) -> None:
        self.added.append(instance)

    async def flush(self) -> None:
        self.flush_count += 1

    async def commit(self) -> None:
        self.commit_count += 1


@pytest.fixture
def audit_engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AuditLog.__table__.create(engine)
    try:
        yield engine
    finally:
        AuditLog.__table__.drop(engine)
        engine.dispose()


def test_audit_log_is_registered_in_metadata():
    load_models()

    assert "audit_logs" in Base.metadata.tables


def test_audit_log_schema(audit_engine):
    inspector = inspect(audit_engine)
    columns = {column["name"]: column for column in inspector.get_columns("audit_logs")}

    assert set(columns) == {
        "id",
        "actor_id",
        "action",
        "entity_type",
        "entity_id",
        "reason",
        "created_at",
    }
    for name in ("id", "action", "entity_type", "created_at"):
        assert columns[name]["nullable"] is False
    for name in ("actor_id", "entity_id", "reason"):
        assert columns[name]["nullable"] is True

    index_names = {index["name"] for index in inspector.get_indexes("audit_logs")}
    assert {
        "ix_audit_logs_actor_id",
        "ix_audit_logs_entity",
        "ix_audit_logs_created_at",
    } <= index_names


def test_audit_log_persists_defaults(audit_engine):
    entity_id = uuid.uuid4()

    with Session(audit_engine) as session:
        entry = AuditLog(
            action="HOLD",
            entity_type="Payment",
            entity_id=entity_id,
        )
        session.add(entry)
        session.commit()

        assert entry.id is not None
        assert entry.created_at is not None

        stored = session.get(AuditLog, entry.id)

    assert stored is not None
    assert stored.action == "HOLD"
    assert stored.entity_type == "Payment"
    assert stored.entity_id == entity_id


def test_service_stages_entry_without_committing():
    session = FakeAsyncSession()
    service = AuditLogService(session)
    entity_id = uuid.uuid4()
    actor_id = uuid.uuid4()

    entry = asyncio.run(
        service.record(
            action="CHARGE",
            entity_type="Payment",
            entity_id=entity_id,
            actor_id=actor_id,
            reason="bill charge",
        )
    )

    assert session.added == [entry]
    assert session.flush_count == 1
    assert session.commit_count == 0
    assert entry.action == "CHARGE"
    assert entry.entity_type == "Payment"
    assert entry.entity_id == entity_id
    assert entry.actor_id == actor_id
    assert entry.reason == "bill charge"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"action": "", "entity_type": "Payment"},
        {"action": "   ", "entity_type": "Payment"},
        {"action": "x" * 65, "entity_type": "Payment"},
        {"action": "HOLD", "entity_type": ""},
        {"action": "HOLD", "entity_type": "x" * 65},
        {"action": "HOLD", "entity_type": "Payment", "reason": "x" * 256},
    ],
)
def test_service_validates_input(kwargs):
    service = AuditLogService(FakeAsyncSession())

    with pytest.raises(ValueError):
        asyncio.run(service.record(**kwargs))
