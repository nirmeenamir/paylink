"""HTTP layer of the Fees admin API (FR-24): auth, validation, commit, status codes."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from datetime import date
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.core.database import get_session
from src.fees.routes import fees_router, get_fee_admin_service
from src.identity.models import UserRole
from src.identity.security import create_token
from src.shared.error_handlers import register_error_handlers
from src.shared.errors import NotFoundError
from src.shared.money import Money


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


class FakeAdminService:
    """Records every call the routes make and can raise a configured error."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.error: Exception | None = None

    def _check(self) -> None:
        if self.error is not None:
            raise self.error

    async def update_limits(self, **kwargs: Any) -> None:
        self.calls.append(("update_limits", kwargs))
        self._check()

    async def update_fee_rule(self, **kwargs: Any) -> None:
        self.calls.append(("update_fee_rule", kwargs))
        self._check()

    async def set_promotion(self, **kwargs: Any) -> None:
        self.calls.append(("set_promotion", kwargs))
        self._check()

    async def clear_promotion(self, **kwargs: Any) -> None:
        self.calls.append(("clear_promotion", kwargs))
        self._check()


@pytest.fixture
def fake_session() -> FakeSession:
    return FakeSession()


@pytest.fixture
def fake_service() -> FakeAdminService:
    return FakeAdminService()


@pytest.fixture
def client(fake_session, fake_service) -> Iterator[TestClient]:
    async def override_session() -> AsyncIterator[FakeSession]:
        yield fake_session

    app = FastAPI()
    register_error_handlers(app)
    app.include_router(fees_router)
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_fee_admin_service] = lambda: fake_service
    with TestClient(app) as test_client:
        yield test_client


def admin_header() -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uuid4(), UserRole.ADMIN)}"}


LIMITS = {"daily_limit": "6000.00", "min_payment": "5.00", "max_payment": "10000.00"}


# ----------------------------------------------------------------------- auth
def test_admin_route_requires_authentication(client, fake_service, fake_session):
    response = client.patch("/admin/fees/limits/basic", json=LIMITS)
    assert response.status_code == 401
    assert fake_service.calls == []
    assert fake_session.commits == 0


def test_admin_route_rejects_non_admin(client, fake_service, fake_session):
    token = create_token(uuid4(), UserRole.CUSTOMER)
    response = client.patch(
        "/admin/fees/limits/basic",
        headers={"Authorization": f"Bearer {token}"},
        json=LIMITS,
    )
    assert response.status_code == 403
    assert fake_service.calls == []
    assert fake_session.commits == 0


# --------------------------------------------------------------------- limits
def test_admin_updates_limits(client, fake_service, fake_session):
    admin_id = uuid4()
    token = create_token(admin_id, UserRole.ADMIN)
    response = client.patch(
        "/admin/fees/limits/basic",
        headers={"Authorization": f"Bearer {token}"},
        json=LIMITS,
    )
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert fake_session.commits == 1
    name, kwargs = fake_service.calls[0]
    assert name == "update_limits"
    assert kwargs["actor_id"] == admin_id
    assert kwargs["verification_level"] == "basic"
    assert kwargs["daily_limit"] == Money("6000.00")
    assert kwargs["min_payment"] == Money("5.00")
    assert kwargs["max_payment"] == Money("10000.00")


def test_invalid_limits_give_422_and_nothing_is_committed(
    client, fake_service, fake_session
):
    fake_service.error = ValueError("daily_limit must be positive")
    response = client.patch(
        "/admin/fees/limits/basic",
        headers=admin_header(),
        json={"daily_limit": "-1.00", "min_payment": "5.00", "max_payment": "10000.00"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["message"] == "daily_limit must be positive"
    assert fake_session.commits == 0


def test_non_numeric_limit_is_refused_before_the_service(
    client, fake_service, fake_session
):
    response = client.patch(
        "/admin/fees/limits/basic",
        headers=admin_header(),
        json={"daily_limit": "abc", "min_payment": "5.00", "max_payment": "10000.00"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert fake_service.calls == []
    assert fake_session.commits == 0


# ------------------------------------------------------------------- fee rule
def test_admin_updates_a_fee_rule(client, fake_service, fake_session):
    service_id = uuid4()
    response = client.patch(
        f"/admin/fees/services/{service_id}/rule",
        headers=admin_header(),
        json={"fee_type": "fixed", "fixed_amount": "3.00"},
    )
    assert response.status_code == 200
    assert fake_session.commits == 1
    name, kwargs = fake_service.calls[0]
    assert name == "update_fee_rule"
    assert kwargs["service_id"] == service_id
    assert kwargs["fee_type"] == "fixed"
    assert kwargs["fixed_amount"] == Money("3.00")
    assert kwargs["percentage"] is None
    assert kwargs["min_fee"] is None


def test_unknown_fee_type_is_rejected_by_request_validation(
    client, fake_service, fake_session
):
    response = client.patch(
        f"/admin/fees/services/{uuid4()}/rule",
        headers=admin_header(),
        json={"fee_type": "free", "fixed_amount": "3.00"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert fake_service.calls == []
    assert fake_session.commits == 0


def test_invalid_fee_values_give_422_and_nothing_is_committed(
    client, fake_service, fake_session
):
    fake_service.error = ValueError("unknown fee type: free")
    response = client.patch(
        f"/admin/fees/services/{uuid4()}/rule",
        headers=admin_header(),
        json={"fee_type": "fixed", "fixed_amount": "3.00"},
    )
    assert response.status_code == 422
    assert fake_session.commits == 0


def test_unknown_service_gives_404(client, fake_service, fake_session):
    fake_service.error = NotFoundError("no fee rule for service")
    response = client.patch(
        f"/admin/fees/services/{uuid4()}/rule",
        headers=admin_header(),
        json={"fee_type": "fixed", "fixed_amount": "3.00"},
    )
    assert response.status_code == 404
    assert fake_session.commits == 0


# ----------------------------------------------------------------- promotions
def test_admin_sets_and_clears_a_promotion(client, fake_service, fake_session):
    service_id = uuid4()
    headers = admin_header()
    set_response = client.put(
        f"/admin/fees/services/{service_id}/promotion",
        headers=headers,
        json={"start": "2026-12-01", "end": "2026-12-31"},
    )
    assert set_response.status_code == 200
    clear_response = client.delete(
        f"/admin/fees/services/{service_id}/promotion",
        headers=headers,
    )
    assert clear_response.status_code == 200
    assert fake_session.commits == 2
    assert [name for name, _ in fake_service.calls] == ["set_promotion", "clear_promotion"]
    assert fake_service.calls[0][1]["service_id"] == service_id
    assert fake_service.calls[0][1]["start"] == date(2026, 12, 1)
    assert fake_service.calls[0][1]["end"] == date(2026, 12, 31)
    assert fake_service.calls[1][1]["service_id"] == service_id


def test_promotion_end_before_start_gives_422(client, fake_service, fake_session):
    fake_service.error = ValueError("promotion end cannot be before its start")
    response = client.put(
        f"/admin/fees/services/{uuid4()}/promotion",
        headers=admin_header(),
        json={"start": "2026-12-31", "end": "2026-12-01"},
    )
    assert response.status_code == 422
    assert fake_session.commits == 0


# ------------------------------------------------------------------ app wiring
def test_the_app_registers_the_fees_admin_routes():
    from src.main import app

    paths = app.openapi()["paths"]
    assert "/admin/fees/limits/{verification_level}" in paths
    assert "/admin/fees/services/{service_id}/rule" in paths
    assert "/admin/fees/services/{service_id}/promotion" in paths
