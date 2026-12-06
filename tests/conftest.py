"""Shared fixtures for all PayLink tests.

Fixtures that need real PayLink code (customer, agent, wallet, billers) are
written as *factories* with a clear TODO. Until the services exist they skip
instead of failing, so CI stays green. Fill in the TODO once Abdallah's
foundation (Money, DB session, WalletService) is merged.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from decimal import Decimal

import pytest

from tests.fakes.audit import RecordingAuditLog
from tests.fakes.clock import FakeClock
from tests.fakes.events import RecordingEventPublisher
from tests.fakes.fraud import StubFraudChain
from tests.fakes.wallet import StubWalletService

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


@pytest.fixture(scope="session")
def db_engine():
    sqlalchemy = pytest.importorskip("sqlalchemy")
    engine = sqlalchemy.create_engine(TEST_DATABASE_URL)
    # TODO: run Alembic migrations (or Base.metadata.create_all) here once
    # Abdallah's baseline exists, e.g.:
    #   from alembic import command; command.upgrade(cfg, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(db_engine) -> Iterator:
    """One transaction per test, rolled back at the end (clean DB every test)."""
    from sqlalchemy.orm import Session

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
# Domain object factories (TODO: connect to real services)
# --------------------------------------------------------------------------


def _not_ready(what: str):
    pytest.skip(f"waiting for {what} to be implemented (see TODO in tests/conftest.py)")


@pytest.fixture
def make_customer(db_session):
    def _make(name: str = "Sara", verified: bool = False):
        # TODO: return AccountService.register(name=..., level=basic/verified)
        _not_ready("accounts_wallet.AccountService")

    return _make


@pytest.fixture
def make_agent(db_session):
    def _make(name: str = "Agent Ali"):
        # TODO: return AccountService.register_agent(name=...)
        _not_ready("accounts_wallet.AccountService (agent role)")

    return _make


@pytest.fixture
def funded_wallet(make_customer):
    def _make(balance: Decimal | str = "1000", verified: bool = False):
        # TODO: customer = make_customer(verified=verified)
        #       WalletService.top_up(customer.wallet_id, Decimal(balance))
        #       return customer
        _not_ready("accounts_wallet.WalletService.top_up")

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
