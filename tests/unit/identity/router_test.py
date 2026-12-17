from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.core.database import get_session
from src.identity import routes
from src.identity.models import UserRole
from src.identity.routes import identity_router
from src.identity.schema import UserResponse
from src.identity.security import create_token
from src.shared.error_handlers import register_error_handlers


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


@pytest.fixture
def fake_session() -> FakeSession:
    return FakeSession()


@pytest.fixture
def route_app(fake_session):
    async def override_session() -> AsyncIterator[FakeSession]:
        yield fake_session

    app = FastAPI()
    register_error_handlers(app)
    app.include_router(identity_router)
    app.dependency_overrides[get_session] = override_session
    return app


@pytest.fixture
def client(route_app) -> Iterator[TestClient]:
    with TestClient(route_app) as test_client:
        yield test_client


@pytest.fixture
def block_calls(monkeypatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def fake_block_user(
        _session,
        user_id: UUID,
        *,
        actor_id: UUID | None,
        reason: str,
        duration: timedelta | None = None,
    ) -> UserResponse:
        calls.append(
            {
                "user_id": user_id,
                "actor_id": actor_id,
                "reason": reason,
                "duration": duration,
            }
        )
        return UserResponse(
            id=user_id,
            name="Blocked User",
            email="blocked@example.org",
            phone="01000000001",
        )

    monkeypatch.setattr(routes, "block_user_service", fake_block_user)
    return calls


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_block_requires_authentication(client, block_calls):
    response = client.post(
        f"/api/user/{uuid4()}/block",
        json={"reason": "Suspicious activity"},
    )

    assert response.status_code == 401
    assert block_calls == []


def test_block_rejects_invalid_token(client, block_calls):
    response = client.post(
        f"/api/user/{uuid4()}/block",
        headers=auth_header("invalid-token"),
        json={"reason": "Suspicious activity"},
    )

    assert response.status_code == 401
    assert block_calls == []


def test_block_rejects_non_admin(client, block_calls):
    token = create_token(uuid4(), UserRole.CUSTOMER)

    response = client.post(
        f"/api/user/{uuid4()}/block",
        headers=auth_header(token),
        json={"reason": "Suspicious activity"},
    )

    assert response.status_code == 403
    assert block_calls == []


def test_block_permanent_resolves_actor_from_admin_token(
    client, block_calls, fake_session
):
    admin_id = uuid4()
    user_id = uuid4()

    response = client.post(
        f"/api/user/{user_id}/block",
        headers=auth_header(create_token(admin_id, UserRole.ADMIN)),
        json={"reason": "Suspicious activity"},
    )

    assert response.status_code == 200
    assert response.json()["id"] == str(user_id)
    assert block_calls == [
        {
            "user_id": user_id,
            "actor_id": admin_id,
            "reason": "Suspicious activity",
            "duration": None,
        }
    ]
    assert fake_session.commits == 1


def test_block_temporary_ignores_actor_id_from_body(
    client, block_calls, fake_session
):
    admin_id = uuid4()
    user_id = uuid4()

    response = client.post(
        f"/api/user/{user_id}/block",
        headers=auth_header(create_token(admin_id, UserRole.ADMIN)),
        json={
            "reason": "Velocity exceeded",
            "duration_minutes": 10,
            "actor_id": str(uuid4()),
        },
    )

    assert response.status_code == 200
    assert block_calls == [
        {
            "user_id": user_id,
            "actor_id": admin_id,
            "reason": "Velocity exceeded",
            "duration": timedelta(minutes=10),
        }
    ]
    assert fake_session.commits == 1


@pytest.mark.parametrize("duration_minutes", [0, -5])
def test_block_rejects_non_positive_duration(
    client, block_calls, fake_session, duration_minutes
):
    response = client.post(
        f"/api/user/{uuid4()}/block",
        headers=auth_header(create_token(uuid4(), UserRole.ADMIN)),
        json={
            "reason": "Suspicious activity",
            "duration_minutes": duration_minutes,
        },
    )

    assert response.status_code == 422
    assert block_calls == []
    assert fake_session.commits == 0


@pytest.mark.parametrize("reason", ["", "   ", "x" * 256])
def test_block_rejects_invalid_reason(
    client, block_calls, fake_session, reason
):
    response = client.post(
        f"/api/user/{uuid4()}/block",
        headers=auth_header(create_token(uuid4(), UserRole.ADMIN)),
        json={"reason": reason},
    )

    assert response.status_code == 422
    assert block_calls == []
    assert fake_session.commits == 0
