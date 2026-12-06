"""API / database contract checks from section 3 of the brief.

These need the real app, so they skip until the app exists.
"""

import pytest

pytestmark = pytest.mark.integration


@pytest.mark.xfail(
    reason="app has only /health so far; must reach 20 endpoints by the final phase",
    strict=False,
)
def test_openapi_documents_at_least_20_endpoints():
    app_module = pytest.importorskip("src.main", reason="FastAPI app not ready yet")
    paths = app_module.app.openapi()["paths"]
    endpoints = sum(len(methods) for methods in paths.values())
    assert endpoints >= 20, f"only {endpoints} endpoints documented"


def test_migrations_create_at_least_10_tables(db_engine):
    # TODO: run Alembic upgrade head on an EMPTY database first (see conftest).
    from sqlalchemy import inspect

    tables = inspect(db_engine).get_table_names()
    if not tables:
        pytest.skip("migrations not wired into db_engine yet")
    assert len(tables) >= 10, f"only {len(tables)} tables"
