"""The migration that creates the commissions table."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect
from sqlalchemy.pool import StaticPool

from src.fees.models import CommissionModel

pytestmark = pytest.mark.unit

VERSIONS = Path(__file__).resolve().parents[2] / "alembic" / "versions"


def load_migration():
    files = sorted(VERSIONS.glob("*_add_commissions.py"))
    assert len(files) == 1, "expected one migration file named *_add_commissions.py"
    spec = importlib.util.spec_from_file_location("add_commissions", files[0])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(step: str, connection) -> None:
    migration = load_migration()
    with Operations.context(MigrationContext.configure(connection)):
        getattr(migration, step)()


@pytest.fixture
def engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    yield engine
    engine.dispose()


def test_it_follows_the_payments_migration():
    assert load_migration().down_revision == "80b611d57904"


def test_upgrade_creates_the_table_with_the_model_columns(engine):
    with engine.begin() as connection:
        run("upgrade", connection)
    inspector = inspect(engine)
    table = CommissionModel.__table__
    columns = {c["name"] for c in inspector.get_columns(table.name)}
    assert columns == {c.name for c in table.columns}


def test_downgrade_removes_the_table(engine):
    with engine.begin() as connection:
        run("upgrade", connection)
    with engine.begin() as connection:
        run("downgrade", connection)
    names = set(inspect(engine).get_table_names())
    assert "commissions" not in names
