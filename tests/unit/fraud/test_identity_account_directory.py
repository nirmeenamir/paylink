"""IdentityAccountDirectory: Fraud's view of blocked accounts, backed by Identity."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.core.config import FraudSettings
from src.fraud.adapters.identity import IdentityAccountDirectory
from src.fraud.domain.blocked_account import BlockedAccountRule
from src.fraud.domain.chain import FraudChain
from src.fraud.domain.models import FraudRequest
from src.fraud.domain.velocity import VelocityRule
from src.identity import service as identity
from src.identity.models import User
from src.shared.errors import NotFoundError
from src.shared.models import AuditLog
from src.shared.money import Money
from tests.fakes.clock import FakeClock
from tests.fakes.fraud_ports import FakePaymentHistory
from tests.unit.fraud.conftest import add_user

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def directory(db_session, clock) -> IdentityAccountDirectory:
    return IdentityAccountDirectory(db_session, clock)


def aware(moment: datetime | None) -> datetime | None:
    """SQLite gives back naive datetimes; Identity treats them as UTC."""
    if moment is not None and moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment


# ------------------------------------------------------------------ is_blocked
async def test_a_normal_account_is_not_blocked(db_session, directory, clock):
    user = await add_user(db_session, "1001")
    assert await directory.is_blocked(str(user.id), clock.now()) is False


async def test_a_temporary_block_is_active_until_it_ends(db_session, directory, clock):
    user = await add_user(db_session, "1002")
    until = clock.now() + timedelta(minutes=10)
    await directory.block_temporarily(str(user.id), until, "velocity rule")
    assert await directory.is_blocked(str(user.id), clock.now()) is True
    assert await directory.is_blocked(str(user.id), until - timedelta(seconds=1)) is True
    assert await directory.is_blocked(str(user.id), until) is False


async def test_a_block_by_support_has_no_end(db_session, directory, clock):
    user = await add_user(db_session, "1003")
    await identity.block_user(db_session, user.id, actor_id=uuid4(), reason="fraud report")
    assert await directory.is_blocked(str(user.id), clock.now() + timedelta(days=365)) is True


async def test_unknown_user_is_not_found(directory, clock):
    with pytest.raises(NotFoundError):
        await directory.is_blocked(str(uuid4()), clock.now())


async def test_user_id_must_be_a_uuid(directory, clock):
    with pytest.raises(ValueError):
        await directory.is_blocked("sara", clock.now())


# ---------------------------------------------------------- block_temporarily
async def test_the_block_ends_exactly_at_the_requested_time(db_session, directory, clock):
    user = await add_user(db_session, "1004")
    until = clock.now() + timedelta(minutes=10)
    await directory.block_temporarily(str(user.id), until, "velocity rule")
    stored = await db_session.get(User, user.id)
    assert aware(stored.blocked_until) == until


async def test_the_block_is_written_to_the_audit_log_without_an_admin(
    db_session, directory, clock
):
    user = await add_user(db_session, "1005")
    await directory.block_temporarily(
        str(user.id), clock.now() + timedelta(minutes=10), "velocity rule"
    )
    entries = (await db_session.scalars(select(AuditLog))).all()
    assert len(entries) == 1
    assert entries[0].action == "USER_BLOCKED"
    assert entries[0].entity_id == user.id
    assert entries[0].actor_id is None
    assert entries[0].reason == "velocity rule"


async def test_blocking_an_already_blocked_account_changes_nothing(db_session, directory, clock):
    user = await add_user(db_session, "1006")
    first_end = clock.now() + timedelta(minutes=10)
    await directory.block_temporarily(str(user.id), first_end, "velocity rule")
    await directory.block_temporarily(
        str(user.id), clock.now() + timedelta(minutes=30), "velocity rule"
    )
    stored = await db_session.get(User, user.id)
    assert aware(stored.blocked_until) == first_end
    entries = (await db_session.scalars(select(AuditLog))).all()
    assert len(entries) == 1


async def test_a_block_that_would_already_be_over_is_ignored(db_session, directory, clock):
    user = await add_user(db_session, "1007")
    await directory.block_temporarily(str(user.id), clock.now() - timedelta(minutes=1), "late")
    assert await directory.is_blocked(str(user.id), clock.now()) is False


async def test_a_very_long_reason_is_shortened(db_session, directory, clock):
    user = await add_user(db_session, "1008")
    await directory.block_temporarily(
        str(user.id), clock.now() + timedelta(minutes=10), "x" * 500
    )
    entry = (await db_session.scalars(select(AuditLog))).one()
    assert len(entry.reason) == 255


async def test_blocking_an_unknown_user_is_not_found(directory, clock):
    with pytest.raises(NotFoundError):
        await directory.block_temporarily(
            str(uuid4()), clock.now() + timedelta(minutes=10), "velocity rule"
        )


# ------------------------------------------ the fraud rules on the real accounts
async def test_rapid_payments_block_the_real_account_for_ten_minutes(
    db_session, directory, clock
):
    user = await add_user(db_session, "1009")
    user_id = str(user.id)
    history = FakePaymentHistory(clock)
    settings = FraudSettings()
    chain = FraudChain(
        [
            BlockedAccountRule(accounts=directory, clock=clock),
            VelocityRule(
                history=history,
                accounts=directory,
                clock=clock,
                max_payments=settings.velocity_max_payments,
                window_seconds=settings.velocity_window_seconds,
                block_minutes=settings.velocity_block_minutes,
            ),
        ]
    )
    request = FraudRequest(user_id=user_id, amount=Money("10"), verification_level="BASIC")

    for _ in range(5):
        assert (await chain.check(request)).passed is True
        history.record(user_id, Money("10"))
        clock.advance(seconds=1)

    sixth = await chain.check(request)
    assert (sixth.passed, sixth.code) == (False, "VELOCITY_EXCEEDED")

    clock.advance(minutes=5)
    seventh = await chain.check(request)
    assert (seventh.passed, seventh.code) == (False, "ACCOUNT_BLOCKED")

    clock.advance(minutes=6)
    assert (await chain.check(request)).passed is True
