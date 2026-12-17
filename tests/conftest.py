"""Shared fixtures for all PayLink tests.

The account factories (``make_customer``, ``make_agent``, ``funded_wallet``)
write real rows into the test database (``users``, ``wallets`` and
``ledger_entries``) so the hard-case and integration tests use the same
schema as the application. ``db_engine`` applies the Alembic migrations on
PostgreSQL; on SQLite (the default when ``TEST_DATABASE_URL`` is not set)
the migrations cannot run because they contain PostgreSQL-specific DDL, so
the same models are created with SQLAlchemy metadata.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.core.database import Base
from src.core.model_registry import load_models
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

# --------------------------------------------------------------------------
# Time
# --------------------------------------------------------------------------


@pytest.fixture
def clock() -> FakeClock:
    """Fake clock starting at 2026-12-07 10:00 UTC. Inject it into services."""
    return FakeClock()


# --------------------------------------------------------------------------
# Collaborator stubs (test-only until the real modules exist)
# --------------------------------------------------------------------------


@pytest.fixture
def wallet_service() -> StubWalletService:
    """Stub WalletService; configure results or inspect recorded calls."""
    return StubWalletService()


@pytest.fixture
def fraud_chain() -> StubFraudChain:
    """Stub FraudChain; returns a configured FraudResult."""
    return StubFraudChain()


@pytest.fixture
def audit_log() -> RecordingAuditLog:
    """Spy for AuditLogService.record; inspect ``entries`` after the test."""
    return RecordingAuditLog()


@pytest.fixture
def event_publisher() -> RecordingEventPublisher:
    """Event publisher that records published events and dispatches them."""
    return RecordingEventPublisher()


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------
# Concurrency tests (HC4) need PostgreSQL because they rely on
# SELECT ... FOR UPDATE. Point TEST_DATABASE_URL at a throwaway test database,
# e.g. postgresql+psycopg://paylink:paylink@localhost:5432/paylink_test
# Without it we fall back to in-memory SQLite (fine for unit-level tests only).

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "sqlite+pysqlite:///:memory:")


def _create_db_engine() -> Engine:
    options: dict = {}
    if TEST_DATABASE_URL.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
        if ":memory:" in TEST_DATABASE_URL:
            options["poolclass"] = StaticPool
    return create_engine(TEST_DATABASE_URL, **options)


def _run_migrations(engine: Engine) -> None:
    from alembic.config import Config

    from alembic import command

    config = Config()
    config.set_main_option("script_location", str(ROOT / "alembic"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


@pytest.fixture(scope="session")
def db_engine() -> Iterator[Engine]:
    load_models()
    engine = _create_db_engine()
    if engine.dialect.name == "sqlite":
        Base.metadata.create_all(engine)
    else:
        _run_migrations(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(db_engine) -> Iterator[Session]:
    """One transaction per test, rolled back at the end (clean DB every test)."""
    connection = db_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection)
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


# --------------------------------------------------------------------------
# Business config (rules from section 2.6 live in config, not in code)
# --------------------------------------------------------------------------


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


# --------------------------------------------------------------------------
# Domain object factories
# --------------------------------------------------------------------------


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
def make_customer(db_session):
    """Factory: create a registered customer with an empty wallet."""

    def _make(name: str = "Sara", verified: bool = False) -> User:
        return _create_account(
            db_session, name, role=UserRole.CUSTOMER, verified=verified
        )

    return _make


@pytest.fixture
def make_agent(db_session):
    """Factory: create a registered agent with an empty wallet."""

    def _make(name: str = "Agent Ali") -> User:
        return _create_account(
            db_session, name, role=UserRole.AGENT, verified=False
        )

    return _make


@pytest.fixture
def funded_wallet(db_session, make_customer):
    """Factory: create a customer whose wallet is topped up by ``balance``."""

    def _make(balance: Decimal | str = "1000", verified: bool = False) -> User:
        amount = Money(balance)
        if amount <= Money.zero():
            raise BadRequestError("amount must be positive")
        customer = make_customer(verified=verified)
        db_session.add(
            LedgerEntry(
                wallet_id=customer.wallet_id,
                entry_type=LedgerEntryType.TOPUP,
                bucket=LedgerBucket.AVAILABLE,
                amount=amount,
                description="test funding",
            )
        )
        db_session.flush()
        return customer

    return _make


@pytest.fixture
def billers():
    """Handles to the mock billers. Base URLs come from the compose/mocks setup."""
    return {
        "electroco": os.getenv("ELECTROCO_URL", "http://localhost:9001"),
        "aquaco": os.getenv("AQUACO_URL", "http://localhost:9002"),
        "topupnet": os.getenv("TOPUPNET_URL", "http://localhost:9003"),
        "sms": os.getenv("SMS_PROVIDER_URL", "http://localhost:9004"),
    }
