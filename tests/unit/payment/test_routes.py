from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.core.database import get_session
from src.identity.models import UserRole
from src.identity.security import create_token
from src.payment import routes as payment_routes
from src.payment.dependencies import get_biller_provider, get_event_publisher
from src.payment.routes import payment_router
from src.payment.schema import BillInquiryResponse
from src.shared.error_handlers import register_error_handlers
from src.shared.events import InMemoryEventPublisher
from src.shared.money import Money

pytestmark = pytest.mark.unit


class FakeSession:
    async def commit(self) -> None:
        return None


@pytest.fixture
def client() -> Iterator[TestClient]:
    async def override_session() -> AsyncIterator[FakeSession]:
        yield FakeSession()

    app = FastAPI()
    register_error_handlers(app)
    app.include_router(payment_router)
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_biller_provider] = lambda: object()
    app.dependency_overrides[get_event_publisher] = InMemoryEventPublisher
    with TestClient(app) as test_client:
        yield test_client


def auth(role: UserRole = UserRole.CUSTOMER) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uuid4(), role)}"}


def payment_body() -> dict[str, object]:
    return {
        "idempotency_key": "idem-1",
        "service_id": str(uuid4()),
        "bill_reference": "BILL-1",
        "fields": {"meter_number": "10000001"},
        "amount": "350.00",
    }


def test_payment_routes_require_authentication(client):
    response = client.post("/api/payments", json=payment_body())

    assert response.status_code == 401


def test_inquiry_rejects_an_invalid_service_id(client):
    response = client.post(
        "/api/billers/ELECTROCO/services/not-a-uuid/inquiry",
        headers=auth(),
        json={"fields": {"meter_number": "10000001"}},
    )

    assert response.status_code == 422


def test_create_payment_rejects_blank_idempotency_key(client):
    body = payment_body() | {"idempotency_key": "   "}
    response = client.post("/api/payments", headers=auth(), json=body)

    assert response.status_code == 422


def test_create_payment_rejects_non_positive_amount(client):
    body = payment_body() | {"amount": "0.00"}
    response = client.post("/api/payments", headers=auth(), json=body)

    assert response.status_code == 422


def test_agent_payment_requires_customer_id(client):
    response = client.post(
        "/api/agents/payments", headers=auth(), json=payment_body()
    )

    assert response.status_code == 422


def test_get_payment_rejects_invalid_payment_id(client):
    response = client.get(
        "/api/payments/not-a-uuid", headers=auth()
    )

    assert response.status_code == 422


def test_refund_request_rejects_blank_reason(client):
    response = client.post(
        f"/api/payments/{uuid4()}/refunds",
        headers=auth(),
        json={"reason": "   "},
    )

    assert response.status_code == 422


def test_refund_decision_rejects_too_long_reason(client):
    response = client.post(
        f"/api/support/refunds/{uuid4()}/approve",
        headers=auth(UserRole.SUPPORT),
        json={"reason": "x" * 256},
    )

    assert response.status_code == 422


def test_list_refunds_rejects_invalid_status(client):
    response = client.get(
        "/api/support/refunds",
        headers=auth(UserRole.SUPPORT),
        params={"status": "NOT_A_STATUS"},
    )

    assert response.status_code == 422


def test_daily_totals_requires_admin(client):
    response = client.get(
        "/api/admin/payments/daily-totals",
        headers=auth(UserRole.CUSTOMER),
        params={"date": "2026-12-16"},
    )

    assert response.status_code == 403


def test_daily_totals_requires_a_date(client):
    response = client.get(
        "/api/admin/payments/daily-totals",
        headers=auth(UserRole.ADMIN),
    )

    assert response.status_code == 422


def test_inquiry_returns_the_response_shape(client, monkeypatch):
    service_id = uuid4()

    async def fake_inquire_bill(
        db, token, biller_code, requested_service_id, fields, **kwargs
    ):
        return BillInquiryResponse(
            service_id=requested_service_id,
            biller_code=biller_code,
            bill_reference="BILL-1",
            customer_name="Customer",
            bill_amount=Money("100.00"),
            fee_amount=Money("2.50"),
            total_amount=Money("102.50"),
        )

    monkeypatch.setattr(
        payment_routes.initiation, "inquire_bill", fake_inquire_bill
    )
    response = client.post(
        f"/api/billers/ELECTROCO/services/{service_id}/inquiry",
        headers=auth(),
        json={"fields": {"meter_number": "10000001"}},
    )

    assert response.status_code == 200
    assert {
        "service_id",
        "biller_code",
        "bill_reference",
        "customer_name",
        "bill_amount",
        "fee_amount",
        "total_amount",
    } <= response.json().keys()


@pytest.mark.skip(reason="FR-28 daily totals service is not implemented yet")
def test_daily_totals_returns_the_response_shape(client):
    response = client.get(
        "/api/admin/payments/daily-totals",
        headers=auth(UserRole.ADMIN),
        params={"date": "2026-12-16"},
    )

    assert response.status_code == 200
    assert {
        "report_date",
        "payments_count",
        "payments_total",
        "fees_earned",
        "commissions_paid",
        "failures_by_biller",
    } <= response.json().keys()
