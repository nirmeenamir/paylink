"""Shared PayLink fixtures backed by PostgreSQL and Alembic.

From the project root, run docker compose --profile test up -d --wait db-test
before pytest. Inside Compose, set TEST_DATABASE_URL to
postgresql+psycopg://paylink:paylink@db-test:5432/paylink_test.

Async tests require CREATEDB on the test server. Each gets its own database
cloned from a migrated template. Use async_session_factory() once per task.
Use async_make_customer, async_make_agent or async_funded_wallet for committed
setup. Sync factories use a separate database and roll back after each test.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session

from alembic import command
from alembic.config import Config
from src.identity.models import User, UserRole, VerificationLevel
from src.identity.security import hash_password
from src.shared.errors import BadRequestError
from src.shared.money import Money
from src.wallet.models import LedgerBucket, LedgerEntry, LedgerEntryType, Wallet
from tests.fakes.audit import RecordingAuditLog
from tests.fakes.clock import FakeClock
from tests.fakes.events import RecordingEventPublisher
from tests.fakes.fraud import StubFraudChain
from tests.fakes.wallet import StubWalletService

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PASSWORD = "Passw0rd!"
TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://paylink:paylink@127.0.0.1:5433/paylink_test",
)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def wallet_service() -> StubWalletService:
    return StubWalletService()


@pytest.fixture
def fraud_chain() -> StubFraudChain:
    return StubFraudChain()


@pytest.fixture
def audit_log() -> RecordingAuditLog:
    return RecordingAuditLog()


@pytest.fixture
def event_publisher() -> RecordingEventPublisher:
    return RecordingEventPublisher()


# Database


def _run_migrations(engine: Engine) -> None:
    """Run alembic/env.py on the test connection, bypassing the app URL."""
    config = Config()
    config.set_main_option("script_location", str(ROOT / "alembic"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


@pytest.fixture(scope="session")
def _test_database_url() -> URL:
    url = make_url(TEST_DATABASE_URL)
    if url.get_backend_name() != "postgresql" or url.database != "paylink_test":
        raise pytest.UsageError(
            "TEST_DATABASE_URL must point to the PostgreSQL database paylink_test."
        )

    return url.set(drivername="postgresql+psycopg")


@pytest.fixture(scope="session")
def db_engine(_test_database_url: URL) -> Iterator[Engine]:
    """Migrate the synchronous database once per pytest session."""
    engine = create_engine(_test_database_url)
    try:
        _run_migrations(engine)
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db_session(db_engine: Engine) -> Iterator[Session]:
    """Keep commits and rollbacks on this session inside the test transaction."""
    with db_engine.connect() as connection:
        transaction = connection.begin()
        try:
            with Session(
                bind=connection, join_transaction_mode="create_savepoint"
            ) as session:
                yield session
        finally:
            if transaction.is_active:
                transaction.rollback()


# Async tests commit real transactions on independent connections.


@contextmanager
def _temporary_database(admin: Engine, template: str = "template0") -> Iterator[URL]:
    """Only drop databases created by this invocation, never the configured DB."""
    name = f"paylink_test_{uuid4().hex}"
    quote = admin.dialect.identifier_preparer.quote_identifier
    with admin.connect() as connection:
        connection.exec_driver_sql(
            f"CREATE DATABASE {quote(name)} TEMPLATE {quote(template)}"
        )
    try:
        yield admin.url.set(database=name)
    finally:
        with admin.connect() as connection:
            connection.exec_driver_sql(f"DROP DATABASE {quote(name)} WITH (FORCE)")


@pytest.fixture(scope="session")
def _db_admin(_test_database_url: URL) -> Iterator[Engine]:
    # CREATE DATABASE and DROP DATABASE must run outside transactions.
    admin = create_engine(_test_database_url, isolation_level="AUTOCOMMIT")
    try:
        yield admin
    finally:
        admin.dispose()


@pytest.fixture(scope="session")
def _async_template(_db_admin: Engine) -> Iterator[str]:
    """Run the same Alembic revisions once for all async tests in this worker."""
    with _temporary_database(_db_admin) as url:
        engine = create_engine(url)
        try:
            _run_migrations(engine)
        finally:
            # PostgreSQL needs the template to have no active connections.
            engine.dispose()
        assert url.database is not None
        yield url.database


@pytest.fixture
def async_database_url(_db_admin: Engine, _async_template: str) -> Iterator[URL]:
    """Use this URL for any extra application connections in the same test."""
    with _temporary_database(_db_admin, _async_template) as url:
        yield url


@pytest_asyncio.fixture
async def async_db_engine(async_database_url: URL) -> AsyncIterator[AsyncEngine]:
    """Psycopg 3 selects its async implementation with create_async_engine."""
    engine = create_async_engine(async_database_url)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
def async_session_factory(
    async_db_engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    """Open a separate session for each concurrent operation."""
    return async_sessionmaker(async_db_engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def async_db_session(
    async_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """Single-task session for service tests or reading committed results."""
    async with async_session_factory() as session:
        yield session


# Business rules


@pytest.fixture
def rules() -> dict:
    """Expected business-rule values, used to assert behaviour in tests."""
    return {
        "daily_limit_basic": Decimal("5000"),
        "daily_limit_verified": Decimal("30000"),
        "min_payment": Decimal("5"),
        "max_payment": Decimal("10000"),
        "fee_electricity_water": Decimal("2.50"),
        "fee_mobile_percent": Decimal("0.015"),
        "fee_mobile_min": Decimal("1"),
        "fee_internet_low": Decimal("2"),
        "fee_internet_high": Decimal("4"),
        "fee_internet_threshold": Decimal("200"),
        "agent_commission_share": Decimal("0.40"),
        "velocity_max_payments": 5,
        "velocity_window_seconds": 60,
        "velocity_block_minutes": 10,
        "biller_timeout_seconds": 10,
        "unknown_retry_minutes": (1, 5, 15),
        "notification_max_retries": 3,
    }


# Domain object factories


def _create_account(
    session: Session, name: str, *, role: UserRole, verified: bool
) -> User:
    token = uuid4().hex
    user = User(
        full_name=name,
        phone=f"010{int(token[:8], 16) % 100_000_000:08d}",
        email=f"user-{token[:12]}@example.com",
        password_hash=hash_password(DEFAULT_PASSWORD),
        role=role,
        verification_level=(
            VerificationLevel.VERIFIED if verified else VerificationLevel.BASIC
        ),
    )
    session.add(user)
    session.flush()
    wallet = Wallet(user_id=user.id)
    session.add(wallet)
    session.flush()
    user.wallet_id = wallet.id
    user.password = DEFAULT_PASSWORD
    return user


@pytest.fixture
def make_customer(db_session: Session):
    """Create a registered customer with an empty wallet."""

    def _make(name: str = "Sara", verified: bool = False) -> User:
        return _create_account(
            db_session, name, role=UserRole.CUSTOMER, verified=verified
        )

    return _make


@pytest.fixture
def make_agent(db_session: Session):
    """Create a registered agent with an empty wallet."""

    def _make(name: str = "Agent Ali") -> User:
        return _create_account(db_session, name, role=UserRole.AGENT, verified=False)

    return _make


def _positive_amount(balance: Decimal | str) -> Money:
    amount = Money(balance)
    if amount <= Money.zero():
        raise BadRequestError("amount must be positive")
    return amount


def _fund(session: Session, customer: User, amount: Money) -> None:
    session.add(
        LedgerEntry(
            wallet_id=customer.wallet_id,
            entry_type=LedgerEntryType.TOPUP,
            bucket=LedgerBucket.AVAILABLE,
            amount=amount,
            description="test funding",
        )
    )
    session.flush()


@pytest.fixture
def funded_wallet(db_session: Session, make_customer):
    """Create a customer whose wallet is topped up by balance."""

    def _make(balance: Decimal | str = "1000", verified: bool = False) -> User:
        amount = _positive_amount(balance)
        customer = make_customer(verified=verified)
        _fund(db_session, customer, amount)
        return customer

    return _make


# Async factories reuse the same ORM setup through AsyncSession.run_sync.


async def _committed_account(
    factory: async_sessionmaker[AsyncSession],
    name: str,
    *,
    role: UserRole,
    verified: bool,
    amount: Money | None = None,
) -> User:
    """Commit user, wallet and optional funding atomically before returning."""
    async with factory.begin() as session:
        user = await session.run_sync(
            _create_account, name, role=role, verified=verified
        )
        if amount is not None:
            await session.run_sync(_fund, user, amount)
    return user


@pytest.fixture
def async_make_customer(async_session_factory: async_sessionmaker[AsyncSession]):
    async def _make(name: str = "Sara", verified: bool = False) -> User:
        return await _committed_account(
            async_session_factory, name, role=UserRole.CUSTOMER, verified=verified
        )

    return _make


@pytest.fixture
def async_make_agent(async_session_factory: async_sessionmaker[AsyncSession]):
    async def _make(name: str = "Agent Ali") -> User:
        return await _committed_account(
            async_session_factory, name, role=UserRole.AGENT, verified=False
        )

    return _make


@pytest.fixture
def async_funded_wallet(async_session_factory: async_sessionmaker[AsyncSession]):
    async def _make(balance: Decimal | str = "1000", verified: bool = False) -> User:
        return await _committed_account(
            async_session_factory,
            "Sara",
            role=UserRole.CUSTOMER,
            verified=verified,
            amount=_positive_amount(balance),
        )

    return _make


@pytest.fixture
def billers():
    """Prefer Compose base URLs while supporting the original test settings."""

    def _url(provider: str, legacy_key: str, port: int) -> str:
        return (
            os.getenv(f"{provider}_BASE_URL")
            or os.getenv(legacy_key)
            or f"http://localhost:{port}"
        )

    return {
        "electroco": _url("ELECTROCO", "ELECTROCO_URL", 9001),
        "aquaco": _url("AQUACO", "AQUACO_URL", 9002),
        "topupnet": _url("TOPUPNET", "TOPUPNET_URL", 9003),
        "sms": _url("SMS", "SMS_PROVIDER_URL", 9004),
    }
