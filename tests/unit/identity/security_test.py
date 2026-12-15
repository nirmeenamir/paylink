from datetime import timedelta
from uuid import UUID, uuid4

import jwt
import pytest

from src.core.clock import SystemClock
from src.identity import security
from src.identity.models import UserRole
from src.identity.security import (
    AuthSettings,
    create_token,
    decode_token,
    hash_password,
    oauth2_scheme,
    verify_password,
)
from src.shared.errors import ForbiddenError, UnauthorizedError

_clock = SystemClock()
# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def auth_settings(monkeypatch):
    settings = AuthSettings(
        secret_key="test-secret-key-for-unit-tests-only-123456",
        algorithm="HS256",
        access_token_expire_minutes=30,
    )

    monkeypatch.setattr(security, "settings", settings)

    return settings


@pytest.fixture
def user_id() -> UUID:
    return uuid4()


@pytest.fixture
def password() -> str:
    return "FishInThePercolator"


@pytest.fixture
def hashed_password(password) -> str:
    return hash_password(password)


@pytest.fixture
def token_payload(user_id) -> dict:
    now = _clock.now()

    return {
        "sub": str(user_id),
        "role": "customer",
        "iat": now,
        "exp": now + timedelta(minutes=30),
    }


@pytest.fixture
def valid_token(token_payload, auth_settings) -> str:
    return jwt.encode(
        token_payload,
        auth_settings.secret_key,
        algorithm=auth_settings.algorithm,
    )


# --------------------------------------------------------------------------
# Test AuthSettings
# --------------------------------------------------------------------------


def test_auth_settings(auth_settings):
    assert auth_settings.secret_key == "test-secret-key-for-unit-tests-only-123456"
    assert auth_settings.algorithm == "HS256"
    assert auth_settings.access_token_expire_minutes == 30


def test_auth_settings_immutable(auth_settings):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        auth_settings.secret_key = "another-secret"


# --------------------------------------------------------------------------
# Test Hash Password
# --------------------------------------------------------------------------


def test_hash_password(password):
    hashed = hash_password(password)

    assert isinstance(hashed, str)
    assert hashed != password
    assert len(hashed) > 0


def test_hash_password_generates_unique_hashes(password):
    first_hash = hash_password(password)
    second_hash = hash_password(password)

    assert first_hash != second_hash


# --------------------------------------------------------------------------
# Test Verify Password
# --------------------------------------------------------------------------


def test_verify_correct_password(password, hashed_password):
    assert verify_password(password, hashed_password) is True


def test_verify_incorrect_password(hashed_password):
    assert verify_password("WrongPassword", hashed_password) is False


def test_verify_password_case_sensitive(password, hashed_password):
    assert verify_password(password.lower(), hashed_password) is False


def test_verify_empty_password(hashed_password):
    assert verify_password("", hashed_password) is False


def test_verify_unknown_hash(password):
    assert verify_password(password, "invalid-hash") is False


def test_verify_empty_hash(password):
    assert verify_password(password, "") is False


def test_verify_plaintext_as_hash(password):
    assert verify_password(password, password) is False


# --------------------------------------------------------------------------
# Test Create Token
# --------------------------------------------------------------------------


def test_create_token(user_id):
    token = create_token(user_id, "customer")

    assert isinstance(token, str)
    assert len(token.split(".")) == 3


def test_create_token_payload(user_id, auth_settings):
    token = create_token(user_id, "customer")

    payload = jwt.decode(
        token,
        auth_settings.secret_key,
        algorithms=[auth_settings.algorithm],
    )

    assert payload["sub"] == str(user_id)
    assert payload["role"] == "customer"
    assert "iat" in payload
    assert "exp" in payload


@pytest.mark.parametrize("role", list(UserRole))
def test_create_token_with_enum_role(user_id, role, auth_settings):
    token = create_token(user_id, role)

    payload = jwt.decode(
        token,
        auth_settings.secret_key,
        algorithms=[auth_settings.algorithm],
    )

    assert payload["role"] == role.value


def test_create_token_expiration(user_id, auth_settings):
    token = create_token(user_id, "customer")

    payload = jwt.decode(
        token,
        auth_settings.secret_key,
        algorithms=[auth_settings.algorithm],
    )

    assert isinstance(payload["iat"], int)
    assert isinstance(payload["exp"], int)
    assert payload["exp"] > payload["iat"]

    assert (
        payload["exp"] - payload["iat"]
        == auth_settings.access_token_expire_minutes * 60
    )


def test_create_token_issued_at(user_id, auth_settings):
    before = int(_clock.now().timestamp())

    token = create_token(user_id, "customer")

    after = int(_clock.now().timestamp())

    payload = jwt.decode(
        token,
        auth_settings.secret_key,
        algorithms=[auth_settings.algorithm],
    )

    assert before <= payload["iat"] <= after


def test_create_token_algorithm(user_id, auth_settings):
    token = create_token(user_id, "customer")

    header = jwt.get_unverified_header(token)

    assert header["alg"] == auth_settings.algorithm
    assert header["typ"] == "JWT"


# --------------------------------------------------------------------------
# Test Decode Token
# --------------------------------------------------------------------------


def test_decode_valid_token(valid_token, user_id):
    payload = decode_token(valid_token)

    assert isinstance(payload, dict)
    assert payload["sub"] == str(user_id)
    assert payload["role"] == "customer"
    assert "iat" in payload
    assert "exp" in payload


def test_decode_expired_token(token_payload, auth_settings):
    now = _clock.now()

    token_payload["iat"] = now - timedelta(hours=2)
    token_payload["exp"] = now - timedelta(hours=1)

    token = jwt.encode(
        token_payload,
        auth_settings.secret_key,
        algorithm=auth_settings.algorithm,
    )

    with pytest.raises(UnauthorizedError):
        decode_token(token)


def test_decode_invalid_signature(token_payload):
    token = jwt.encode(
        token_payload,
        "another-secret-key-for-testing-only-123456",
        algorithm="HS256",
    )

    with pytest.raises(UnauthorizedError):
        decode_token(token)


def test_decode_invalid_algorithm(token_payload, auth_settings):
    token = jwt.encode(
        token_payload,
        auth_settings.secret_key,
        algorithm="HS512",
    )

    with pytest.raises(UnauthorizedError):
        decode_token(token)


@pytest.mark.parametrize(
    "token",
    [
        "",
        "invalid-token",
        "abc.def.ghi",
        "Bearer invalid-token",
        "not.a.valid.jwt",
    ],
)
def test_decode_malformed_token(token):
    with pytest.raises(UnauthorizedError):
        decode_token(token)


def test_decode_future_issued_token(token_payload, auth_settings):
    now = _clock.now()

    token_payload["iat"] = now + timedelta(hours=1)
    token_payload["exp"] = now + timedelta(hours=2)

    token = jwt.encode(
        token_payload,
        auth_settings.secret_key,
        algorithm=auth_settings.algorithm,
    )

    with pytest.raises(UnauthorizedError):
        decode_token(token)


def test_decode_token_unauthorized_headers():
    with pytest.raises(UnauthorizedError) as exc_info:
        decode_token("invalid-token")

    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}


# --------------------------------------------------------------------------
# Test Admin Dependency
# --------------------------------------------------------------------------


def test_get_current_admin_returns_user_id(user_id):
    token = create_token(user_id, UserRole.ADMIN)

    assert security.get_current_admin(token) == user_id


def test_get_current_admin_rejects_non_admin(user_id):
    token = create_token(user_id, UserRole.CUSTOMER)

    with pytest.raises(ForbiddenError):
        security.get_current_admin(token)


@pytest.mark.parametrize("token", ["", "invalid-token"])
def test_get_current_admin_rejects_invalid_token(token):
    with pytest.raises(UnauthorizedError):
        security.get_current_admin(token)


def test_get_current_admin_rejects_malformed_subject(
    token_payload, auth_settings
):
    token_payload["role"] = UserRole.ADMIN.value
    token_payload["sub"] = "not-a-uuid"
    token = jwt.encode(
        token_payload,
        auth_settings.secret_key,
        algorithm=auth_settings.algorithm,
    )

    with pytest.raises(UnauthorizedError):
        security.get_current_admin(token)


# --------------------------------------------------------------------------
# Test Required Token Claims
# --------------------------------------------------------------------------


@pytest.mark.parametrize("claim", ["sub", "role", "iat", "exp"])
def test_decode_token_missing_claim(
    claim,
    token_payload,
    auth_settings,
):
    del token_payload[claim]

    token = jwt.encode(
        token_payload,
        auth_settings.secret_key,
        algorithm=auth_settings.algorithm,
    )

    with pytest.raises(UnauthorizedError):
        decode_token(token)


# --------------------------------------------------------------------------
# Test Token Round Trip
# --------------------------------------------------------------------------


def test_create_and_decode_token(user_id):
    token = create_token(user_id, "customer")

    payload = decode_token(token)

    assert UUID(payload["sub"]) == user_id
    assert payload["role"] == "customer"


# --------------------------------------------------------------------------
# Test OAuth2 Scheme
# --------------------------------------------------------------------------


def test_oauth2_token_url():
    assert oauth2_scheme.model.flows.password.tokenUrl == "/auth/login"
