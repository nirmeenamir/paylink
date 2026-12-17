"""The migration that seeds the basic and verified limit_configs rows."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from src.fees.models import LimitConfigModel
from src.shared.money import Money

pytestmark = pytest.mark.unit

VERSIONS = Path(__file__).resolve().parents[2] / "alembic" / "versions"


def load_migration():
    files = sorted(VERSIONS.glob("*_seed_limit_configs.py"))
    assert len(files) == 1, "expected one migration file named *_seed_limit_configs.py"
    spec = importlib.util.spec_from_file_location("seed_limit_configs", files[0])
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
    LimitConfigModel.__table__.create(engine)
    try:
        yield engine
    finally:
        engine.dispose()


def limits(engine) -> list[tuple[str, Money, Money, Money]]:
    with engine.connect() as connection:
        rows = connection.execute(
            sa.select(
                LimitConfigModel.__table__.c.verification_level,
                LimitConfigModel.__table__.c.daily_limit,
                LimitConfigModel.__table__.c.min_payment,
                LimitConfigModel.__table__.c.max_payment,
            ).order_by(LimitConfigModel.__table__.c.verification_level)
        )
        return [
            (
                row.verification_level,
                Money(row.daily_limit),
                Money(row.min_payment),
                Money(row.max_payment),
            )
            for row in rows
        ]


def test_it_follows_the_commissions_migration():
    assert load_migration().down_revision == "a1b2c3d4e5f6"


def test_upgrade_seeds_the_basic_and_verified_limit_configs(engine):
    with engine.begin() as connection:
        run("upgrade", connection)

    assert limits(engine) == [
        ("basic", Money("5000.00"), Money("5.00"), Money("10000.00")),
        ("verified", Money("30000.00"), Money("5.00"), Money("10000.00")),
    ]


def test_downgrade_removes_the_seeded_rows(engine):
    with engine.begin() as connection:
        run("upgrade", connection)
    assert len(limits(engine)) == 2

    with engine.begin() as connection:
        run("downgrade", connection)

    assert limits(engine) == []
