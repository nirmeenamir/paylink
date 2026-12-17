"""API / database contract checks from section 3 of the brief."""

import pytest
from sqlalchemy import inspect

pytestmark = pytest.mark.integration


def test_openapi_documents_at_least_20_endpoints():
    app_module = pytest.importorskip("src.main", reason="FastAPI app not ready yet")
    paths = app_module.app.openapi()["paths"]
    endpoints = sum(len(methods) for methods in paths.values())
    assert endpoints >= 20, f"only {endpoints} endpoints documented"


@pytest.mark.asyncio
async def test_migrations_create_at_least_10_tables(db_engine):
    def table_names(connection):
        return inspect(connection).get_table_names()

    async with db_engine.connect() as connection:
        tables = await connection.run_sync(table_names)
    assert len(tables) >= 10, f"only {len(tables)} tables"
