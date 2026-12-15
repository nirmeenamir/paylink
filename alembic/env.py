import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import context
from src.core.config import get_database_settings
from src.core.database import Base
from src.core.model_registry import load_models
from src.shared.money import MoneyType

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

load_models()

target_metadata = Base.metadata


def render_item(type_, obj, autogen_context):
    """Write Money columns as plain NUMERIC(18, 2) in migrations, so a
    migration never imports application code."""
    if type_ == "type" and isinstance(obj, MoneyType):
        return "sa.Numeric(precision=18, scale=2)"
    return False


def run_migrations_offline() -> None:
    url = get_database_settings().database_url.render_as_string(
        hide_password=False
    )
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
        render_item=render_item,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        render_item=render_item,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = create_async_engine(
        get_database_settings().database_url,
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        do_run_migrations(connection)
    else:
        asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()