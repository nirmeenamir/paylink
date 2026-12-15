"""Identity service contracts. Each test needs a fresh async db_session."""
from datetime import UTC, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from src.identity import service
from src.identity.models import User, UserRole, VerificationLevel
from src.identity.schema import ReadUser, Token, UserResponse
from src.identity.security import (
    create_token,
    decode_token,
    hash_password,
    verify_password,
)
from src.shared.errors import ConflictError, NotFoundError, UnauthorizedError
from src.shared.models import AuditLog

pytestmark = pytest.mark.asyncio

ACTIONS = (
    service.block_user,
    service.unblock_user,
    service.verify_user,
)
OPERATIONS = (service.get_user, *ACTIONS)


@pytest.fixture
def details(user_sample):
    return {
        "name": user_sample.name,
        "email": user_sample.email,
        "phone": user_sample.phone,
        "password": user_sample.password,
    }


@pytest_asyncio.fixture
async def customer(db_session, details):
    user = User(
        full_name=details["name"],
        phone=details["phone"],
        email=details["email"],
        password_hash=hash_password(details["password"]),
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


@pytest_asyncio.fixture
async def admin(db_session, customer):
    user = User(
        full_name="Test Admin",
        phone="01000000002",
        email="admin@example.org",
        password_hash=customer.password_hash,
        role=UserRole.ADMIN,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


async def count_users(session):
    return await session.scalar(select(func.count()).select_from(User))


def auth_token(user: User) -> str:
    return create_token(user.id, user.role)


ACTION_REASONS = {
    service.block_user: "blocked for testing",
    service.unblock_user: "unblocked for testing",
}


def action_kwargs(operation) -> dict[str, str]:
    reason = ACTION_REASONS.get(operation)
    return {"reason": reason} if reason else {}


def assert_public_user(response, user_id):
    assert isinstance(response, UserResponse)
    assert response.id == user_id
    assert {"password", "password_hash"}.isdisjoint(response.model_dump())


def assert_read_user(response: ReadUser, user: User) -> None:
    assert response.id == user.id
    assert response.name == user.full_name
    assert response.phone == user.phone
    assert response.email == user.email
    assert response.role == user.role
    assert response.verification == user.verification_level
    assert response.is_blocked == user.is_blocked
    assert response.blocked_until == user.blocked_until
    assert {"password", "password_hash"}.isdisjoint(response.model_dump())


def assert_auth_result(result, user_id):
    token, response = result
    assert isinstance(token, Token)
    assert token.token_type == "bearer"
    assert decode_token(token.access_token)["sub"] == str(user_id)
    assert_public_user(response, user_id)


# Registration

async def test_basic_register(db_session, details):
    result = await service.register(db_session, **details)
    user = (await db_session.scalars(select(User))).one()

    assert user.full_name == details["name"]
    assert user.phone == details["phone"]
    assert user.email == details["email"]
    assert user.password_hash != details["password"]
    assert verify_password(details["password"], user.password_hash)
    assert_auth_result(result, user.id)


@pytest.mark.parametrize(
    "changes, code",
    [
        ({"email": "another@example.org"}, "PHONE_NUMBER_EXISTS"),
    ],
)
async def test_duplicate_registration(db_session, customer, details, changes, code):
    original_id = customer.id
    with pytest.raises(ConflictError) as error:
        await service.register(db_session, **(details | changes))
    assert error.value.code == code
    assert await count_users(db_session) == 1
    assert await db_session.get(User, original_id) is not None

    await service.register(
        db_session,
        **(details | {"phone": "01000000009"}),
    )
    assert await count_users(db_session) == 2


async def test_repeated_registration(db_session, customer, details):
    with pytest.raises(ConflictError):
        await service.register(db_session, **details)
    assert await count_users(db_session) == 1


@pytest.mark.parametrize("field", ["name", "phone", "email", "password"])
@pytest.mark.parametrize("value", [None, "", "   "])
async def test_register_missing_value(db_session, details, field, value):
    with pytest.raises(ValueError):
        await service.register(db_session, **(details | {field: value}))
    assert await count_users(db_session) == 0


async def test_invalid_email(db_session, details):
    with pytest.raises(ValueError):
        await service.register(db_session, **(details | {"email": "bad-address"}))
    assert await count_users(db_session) == 0


async def test_token_failure_rolls_back(db_session, details, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("signing failed")

    monkeypatch.setattr(service, "create_token", fail)
    with pytest.raises(RuntimeError, match="signing failed"):
        await service.register(db_session, **details)
    assert await count_users(db_session) == 0


# Login

async def test_login(db_session, customer, details):
    result = await service.login(db_session, customer.phone, details["password"])
    assert_auth_result(result, customer.id)
    assert await count_users(db_session) == 1


async def test_login_rejects_active_temporary_block(
    db_session, customer, details, clock
):
    customer.is_blocked = True
    customer.blocked_until = clock.now() + timedelta(minutes=10)
    await db_session.commit()

    with pytest.raises(UnauthorizedError):
        await service.login(
            db_session,
            customer.phone,
            details["password"],
            clock=clock,
        )


async def test_login_allows_expired_temporary_block(
    db_session, customer, details, clock
):
    customer.is_blocked = True
    customer.blocked_until = clock.now() - timedelta(minutes=1)
    await db_session.commit()

    result = await service.login(
        db_session,
        customer.phone,
        details["password"],
        clock=clock,
    )
    assert_auth_result(result, customer.id)
    await db_session.refresh(customer)
    assert customer.is_blocked is False
    assert customer.blocked_until is None


@pytest.mark.parametrize(
    "field, value",
    [("phone", "01000000009"), ("password", "WrongPassword123")],
)
async def test_invalid_credentials(db_session, customer, details, field, value):
    credentials = {"phone": customer.phone, "password": details["password"]}
    credentials[field] = value
    with pytest.raises(UnauthorizedError):
        await service.login(db_session, **credentials)


@pytest.mark.parametrize("field", ["phone", "password"])
@pytest.mark.parametrize("value", [None, "", "   "])
async def test_login_missing_value(db_session, details, field, value):
    credentials = {key: details[key] for key in ("phone", "password")}
    credentials[field] = value
    with pytest.raises(ValueError):
        await service.login(db_session, **credentials)


# Lookup and authorization

async def test_get_own_user(db_session, customer):
    result = await service.get_user(db_session, customer.id, token=auth_token(customer))
    assert_read_user(result, customer)


async def test_get_user_with_none_returns_current_user(db_session, customer):
    result = await service.get_user(db_session, None, token=auth_token(customer))
    assert_read_user(result, customer)


async def test_admin_get_user(db_session, customer, admin):
    result = await service.get_user(db_session, customer.id, token=auth_token(admin))
    assert_read_user(result, customer)


@pytest.mark.parametrize("operation", OPERATIONS)
async def test_unknown_user(db_session, admin, operation):
    from src.shared.errors import NotFoundError

    with pytest.raises(NotFoundError):
        await operation(
            db_session,
            uuid4(),
            token=auth_token(admin),
            **action_kwargs(operation),
        )


@pytest.mark.parametrize("operation", ACTIONS)
async def test_missing_user_id(db_session, admin, operation):
    with pytest.raises(ValueError):
        await operation(
            db_session,
            None,
            token=auth_token(admin),
            **action_kwargs(operation),
        )


@pytest.mark.parametrize("operation", OPERATIONS)
async def test_missing_actor(db_session, customer, operation):
    with pytest.raises(UnauthorizedError):
        await operation(
            db_session,
            customer.id,
            token="",
            **action_kwargs(operation),
        )


@pytest.mark.parametrize("operation", OPERATIONS)
async def test_customer_cannot_manage_another_user(db_session, customer, admin, operation):
    from src.shared.errors import ForbiddenError

    with pytest.raises(ForbiddenError):
        await operation(
            db_session,
            admin.id,
            token=auth_token(customer),
            **action_kwargs(operation),
        )


# Lifecycle

@pytest.mark.parametrize(
    "operation, field, initial, expected",
    [
        (service.block_user, "is_blocked", False, True),
        (service.unblock_user, "is_blocked", True, False),
        (
            service.verify_user,
            "verification_level",
            VerificationLevel.BASIC,
            VerificationLevel.VERIFIED,
        ),
    ],
)
async def test_state_change_and_repeat(
    db_session, customer, admin, operation, field, initial, expected
):
    user_id = customer.id
    assert field in User.__mapper__.attrs
    setattr(customer, field, initial)
    await db_session.commit()

    result = await operation(
        db_session,
        user_id,
        token=auth_token(admin),
        **action_kwargs(operation),
    )
    assert_public_user(result, user_id)
    await db_session.refresh(customer)
    assert getattr(customer, field) is expected

    with pytest.raises(ConflictError):
        await operation(
            db_session,
            user_id,
            token=auth_token(admin),
            **action_kwargs(operation),
        )
    await db_session.refresh(customer)
    assert getattr(customer, field) is expected


async def test_block_then_unblock_login(db_session, customer, admin, details):
    user_id, phone = customer.id, customer.phone
    await service.block_user(
        db_session,
        user_id,
        token=auth_token(admin),
        reason="Suspicious activity",
    )
    with pytest.raises(UnauthorizedError):
        await service.login(db_session, phone, details["password"])
    await service.unblock_user(
        db_session,
        user_id,
        token=auth_token(admin),
        reason="Appeal approved",
    )
    result = await service.login(db_session, phone, details["password"])
    assert_auth_result(result, user_id)


async def test_block_user_records_audit_entry(db_session, customer, admin):
    reason = "Suspicious activity"
    await service.block_user(
        db_session,
        customer.id,
        token=auth_token(admin),
        reason=reason,
    )

    entry = (await db_session.scalars(select(AuditLog))).one()
    assert entry.action == "USER_BLOCKED"
    assert entry.entity_type == "User"
    assert entry.entity_id == customer.id
    assert entry.actor_id == admin.id
    assert entry.reason == reason


async def test_unblock_user_records_audit_entry(db_session, customer, admin):
    customer.is_blocked = True
    await db_session.commit()
    reason = "Appeal approved"

    await service.unblock_user(
        db_session,
        customer.id,
        token=auth_token(admin),
        reason=reason,
    )

    entry = (await db_session.scalars(select(AuditLog))).one()
    assert entry.action == "USER_UNBLOCKED"
    assert entry.entity_type == "User"
    assert entry.entity_id == customer.id
    assert entry.actor_id == admin.id
    assert entry.reason == reason


async def test_verify_user_does_not_record_audit_entry(db_session, customer, admin):
    await service.verify_user(db_session, customer.id, token=auth_token(admin))

    assert (await db_session.scalars(select(AuditLog))).all() == []


@pytest.mark.parametrize(
    "operation, initial, reason",
    [
        (service.block_user, True, "Suspicious activity"),
        (service.unblock_user, False, "Appeal approved"),
    ],
)
async def test_conflict_does_not_record_audit_entry(
    db_session, customer, admin, operation, initial, reason
):
    customer.is_blocked = initial
    await db_session.commit()

    with pytest.raises(ConflictError):
        await operation(
            db_session,
            customer.id,
            token=auth_token(admin),
            reason=reason,
        )

    assert (await db_session.scalars(select(AuditLog))).all() == []


def _as_utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


async def test_block_user_temporary(db_session, customer, admin, clock):
    now = clock.now()
    duration = timedelta(minutes=10)

    result = await service.block_user(
        db_session,
        customer.id,
        actor_id=admin.id,
        reason="Suspicious activity",
        duration=duration,
        clock=clock,
    )

    assert_public_user(result, customer.id)
    await db_session.refresh(customer)
    assert customer.is_blocked is True
    assert _as_utc(customer.blocked_until) == now + duration


async def test_block_user_automated_temporary_records_null_actor(
    db_session, customer, clock
):
    now = clock.now()
    duration = timedelta(minutes=30)
    reason = "Suspicious transaction activity"

    await service.block_user(
        db_session,
        customer.id,
        actor_id=None,
        reason=reason,
        duration=duration,
        clock=clock,
    )

    await db_session.refresh(customer)
    assert customer.is_blocked is True
    assert _as_utc(customer.blocked_until) == now + duration
    entry = (await db_session.scalars(select(AuditLog))).one()
    assert entry.action == "USER_BLOCKED"
    assert entry.entity_type == "User"
    assert entry.entity_id == customer.id
    assert entry.actor_id is None
    assert entry.reason == reason


async def test_block_user_automated_permanent_rejected(db_session, customer):
    with pytest.raises(ValueError, match="temporary"):
        await service.block_user(
            db_session,
            customer.id,
            actor_id=None,
            reason="Suspicious activity",
        )

    await db_session.refresh(customer)
    assert customer.is_blocked is False
    assert customer.blocked_until is None
    assert (await db_session.scalars(select(AuditLog))).all() == []


@pytest.mark.parametrize(
    "duration",
    [timedelta(0), -timedelta(seconds=1), 5],
)
async def test_block_user_invalid_duration(db_session, customer, admin, duration):
    with pytest.raises(ValueError, match="positive"):
        await service.block_user(
            db_session,
            customer.id,
            actor_id=admin.id,
            reason="Suspicious activity",
            duration=duration,
        )

    await db_session.refresh(customer)
    assert customer.is_blocked is False
    assert customer.blocked_until is None
    assert (await db_session.scalars(select(AuditLog))).all() == []


@pytest.mark.parametrize("reason", [None, "", "   ", "x" * 256])
async def test_block_user_invalid_reason(db_session, customer, admin, reason):
    with pytest.raises(ValueError):
        await service.block_user(
            db_session,
            customer.id,
            actor_id=admin.id,
            reason=reason,
        )

    await db_session.refresh(customer)
    assert customer.is_blocked is False
    assert customer.blocked_until is None
    assert (await db_session.scalars(select(AuditLog))).all() == []


async def test_block_user_requires_explicit_actor_id(db_session, customer):
    with pytest.raises(TypeError):
        await service.block_user(
            db_session,
            customer.id,
            reason="Suspicious activity",
        )

    await db_session.refresh(customer)
    assert customer.is_blocked is False
    assert (await db_session.scalars(select(AuditLog))).all() == []


async def test_block_user_rejects_actor_id_with_token(
    db_session, customer, admin
):
    with pytest.raises(ValueError, match="either"):
        await service.block_user(
            db_session,
            customer.id,
            actor_id=admin.id,
            token=auth_token(admin),
            reason="Suspicious activity",
        )

    await db_session.refresh(customer)
    assert customer.is_blocked is False
    assert (await db_session.scalars(select(AuditLog))).all() == []


async def test_block_user_replaces_expired_temporary_block(
    db_session, customer, admin, clock
):
    customer.is_blocked = True
    customer.blocked_until = clock.now() - timedelta(minutes=1)
    await db_session.commit()
    now = clock.now()
    duration = timedelta(minutes=15)

    await service.block_user(
        db_session,
        customer.id,
        actor_id=admin.id,
        reason="New suspicious activity",
        duration=duration,
        clock=clock,
    )

    await db_session.refresh(customer)
    assert customer.is_blocked is True
    assert _as_utc(customer.blocked_until) == now + duration
    entry = (await db_session.scalars(select(AuditLog))).one()
    assert entry.actor_id == admin.id


async def test_block_user_conflicts_with_active_temporary_block(
    db_session, customer, admin, clock
):
    original_until = clock.now() + timedelta(minutes=10)
    customer.is_blocked = True
    customer.blocked_until = original_until
    await db_session.commit()

    with pytest.raises(ConflictError):
        await service.block_user(
            db_session,
            customer.id,
            actor_id=admin.id,
            reason="New suspicious activity",
            duration=timedelta(minutes=20),
            clock=clock,
        )

    await db_session.refresh(customer)
    assert _as_utc(customer.blocked_until) == original_until
    assert (await db_session.scalars(select(AuditLog))).all() == []


async def test_block_user_rolls_back_with_caller_transaction(
    db_session, customer, admin, clock
):
    customer_id = customer.id
    await service.block_user(
        db_session,
        customer_id,
        actor_id=admin.id,
        reason="Suspicious activity",
        duration=timedelta(minutes=10),
        clock=clock,
    )
    await db_session.rollback()

    user = await db_session.get(User, customer_id)
    assert user is not None
    assert user.is_blocked is False
    assert user.blocked_until is None
    assert (await db_session.scalars(select(AuditLog))).all() == []


@pytest.mark.parametrize(
    "blocked, offset, expected",
    [
        (False, None, False),
        (True, None, True),
        (True, timedelta(minutes=10), True),
        (True, timedelta(minutes=-10), False),
    ],
)
async def test_is_blocked(
    db_session, customer, clock, blocked, offset, expected
):
    initial_until = None if offset is None else clock.now() + offset
    customer.is_blocked = blocked
    customer.blocked_until = initial_until
    await db_session.commit()

    result = await service.is_blocked(db_session, customer.id, clock=clock)

    assert result is expected
    await db_session.refresh(customer)
    assert customer.is_blocked is blocked
    assert (customer.blocked_until is None) is (initial_until is None)


async def test_is_blocked_unknown_user(db_session, clock):
    with pytest.raises(NotFoundError):
        await service.is_blocked(db_session, uuid4(), clock=clock)


async def test_is_blocked_missing_user_id(db_session, clock):
    with pytest.raises(ValueError):
        await service.is_blocked(db_session, None, clock=clock)


async def test_public_identity_block_interface(db_session, customer, clock):
    from src.identity import block_user, is_blocked

    await block_user(
        db_session,
        customer.id,
        actor_id=None,
        reason="Suspicious transaction activity",
        duration=timedelta(minutes=30),
        clock=clock,
    )

    assert await is_blocked(db_session, customer.id, clock=clock) is True
