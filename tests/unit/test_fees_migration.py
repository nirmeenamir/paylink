"""The migration that creates fee_rules and limit_configs."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect
from sqlalchemy.pool import StaticPool

from src.fees.models import FeeRuleModel, LimitConfigModel

pytestmark = pytest.mark.unit

VERSIONS = Path(__file__).resolve().parents[2] / "alembic" / "versions"


def load_migration():
    files = sorted(VERSIONS.glob("*_add_fee_tables.py"))
    assert len(files) == 1, "expected one migration file named *_add_fee_tables.py"
    spec = importlib.util.spec_from_file_location("add_fee_tables", files[0])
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


def test_it_follows_the_biller_catalog_migration():
    assert load_migration().down_revision == "c4a7e2d9b1f3"


def test_upgrade_creates_the_tables_with_the_model_columns(engine):
    with engine.begin() as connection:
        run("upgrade", connection)
    inspector = inspect(engine)
    for model in (FeeRuleModel, LimitConfigModel):
        table = model.__table__
        columns = {c["name"] for c in inspector.get_columns(table.name)}
        assert columns == {c.name for c in table.columns}


def test_downgrade_removes_the_tables(engine):
    with engine.begin() as connection:
        run("upgrade", connection)
    with engine.begin() as connection:
        run("downgrade", connection)
    names = set(inspect(engine).get_table_names())
    assert "fee_rules" not in names
    assert "limit_configs" not in names
