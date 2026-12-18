"""HTTP layer of the TopUpNet callback endpoint (FR-14, hard case 6 contract)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.biller_integration.routes import (
    callback_router,
    get_payment_callback_handler,
    get_topupnet_adapter,
)
from src.biller_integration.topupnet import TopUpNetAdapter
from src.core.database import get_session
from src.payment.ports.biller import BillerOutcome, BillerResult
from src.shared.error_handlers import register_error_handlers
from src.shared.errors import NotFoundError

pytestmark = pytest.mark.unit

BASE_URL = "http://topupnet-mock:9003"
CALLBACK_URL = "http://app:8000/callbacks/topupnet"
PATH = "/callbacks/topupnet"


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


class FakePayment:
    """Records what the endpoint passes to Payment and can raise an error."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, BillerResult]] = []
        self.error: Exception | None = None

    async def apply_biller_result(self, reference: str, result: BillerResult) -> None:
        self.calls.append((reference, result))
        if self.error is not None:
            raise self.error


def make_adapter() -> TopUpNetAdapter:
    return TopUpNetAdapter(BASE_URL, callback_url=CALLBACK_URL, timeout=10.0)


def success_payload() -> dict[str, str]:
    return {
        "reference": "PL-20261210-000125",
        "topupnet_id": "TN-000001",
        "status": "SUCCESS",
        "timestamp": "2026-12-10T09:33:00Z",
    }


@pytest.fixture
def fake_session() -> FakeSession:
    return FakeSession()


@pytest.fixture
def fake_payment() -> FakePayment:
    return FakePayment()


@pytest.fixture
def client(fake_session: FakeSession, fake_payment: FakePayment) -> Iterator[TestClient]:
    async def override_session() -> AsyncIterator[FakeSession]:
        yield fake_session

    app = FastAPI()
    register_error_handlers(app)
    app.include_router(callback_router)
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_topupnet_adapter] = make_adapter
    app.dependency_overrides[get_payment_callback_handler] = lambda: fake_payment
    with TestClient(app) as test_client:
        yield test_client


def test_success_callback_is_translated_and_given_to_payment(client, fake_session, fake_payment):
    response = client.post(PATH, json=success_payload())

    assert response.status_code == 200
    assert response.json() == {"status": "received"}
    assert fake_session.commits == 1
    assert len(fake_payment.calls) == 1
    reference, result = fake_payment.calls[0]
    assert reference == "PL-20261210-000125"
    assert result.outcome == BillerOutcome.CONFIRMED
    assert result.biller_transaction_id == "TN-000001"
    assert result.error_code is None


def test_failed_callback_keeps_the_error_code(client, fake_payment):
    payload = {
        **success_payload(),
        "status": "FAILED",
        "error_code": "OPERATOR_REJECTED",
    }

    response = client.post(PATH, json=payload)

    assert response.status_code == 200
    _, result = fake_payment.calls[0]
    assert result.outcome == BillerOutcome.REFUSED
    assert result.error_code == "OPERATOR_REJECTED"


def test_duplicate_callback_answers_200_both_times(client, fake_session, fake_payment):
    """Hard case 6: PayLink must answer 200 to the duplicate too.

    Both callbacks are translated; Payment ignores and logs the second one.
    """
    first = client.post(PATH, json=success_payload())
    second = client.post(PATH, json=success_payload())

    assert first.status_code == 200
    assert second.status_code == 200
    assert fake_session.commits == 2
    assert [call[0] for call in fake_payment.calls] == [
        "PL-20261210-000125",
        "PL-20261210-000125",
    ]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"reference": "PL-1"},
        {"reference": "", "status": "SUCCESS"},
        {"reference": "PL-1", "status": "PENDING"},
    ],
    ids=["empty", "no-status", "blank-reference", "unknown-status"],
)
def test_invalid_callback_is_400_and_not_given_to_payment(
    client, fake_session, fake_payment, payload
):
    response = client.post(PATH, json=payload)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_CALLBACK"
    assert fake_payment.calls == []
    assert fake_session.commits == 0


def test_payment_error_is_propagated_and_nothing_is_committed(
    client, fake_session, fake_payment
):
    fake_payment.error = NotFoundError("Payment not found", code="PAYMENT_NOT_FOUND")

    response = client.post(PATH, json=success_payload())

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "PAYMENT_NOT_FOUND"
    assert fake_session.commits == 0


def test_main_registers_the_callback_route():
    from src.main import app

    paths = app.openapi()["paths"]

    assert "/callbacks/topupnet" in paths
    assert "post" in paths["/callbacks/topupnet"]


def test_callback_passes_the_shared_publisher_to_payment(monkeypatch):
    """Regression: the callback must pass the shared publisher to Payment."""
    from src.biller_integration import routes as callback_routes
    from src.payment.dependencies import get_event_publisher

    captured: dict[str, object] = {}

    async def fake_apply_biller_result(db, reference, result, *, publisher):
        captured["db"] = db
        captured["reference"] = reference
        captured["result"] = result
        captured["publisher"] = publisher
        return None

    monkeypatch.setattr(
        callback_routes, "apply_biller_result", fake_apply_biller_result
    )
    publisher = object()
    session = FakeSession()

    async def override_session() -> AsyncIterator[FakeSession]:
        yield session

    async def override_publisher() -> AsyncIterator[object]:
        yield publisher

    app = FastAPI()
    register_error_handlers(app)
    app.include_router(callback_router)
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_topupnet_adapter] = make_adapter
    app.dependency_overrides[get_event_publisher] = override_publisher

    with TestClient(app) as test_client:
        response = test_client.post(PATH, json=success_payload())

    assert response.status_code == 200
    assert captured["db"] is session
    assert captured["reference"] == "PL-20261210-000125"
    assert captured["result"].outcome == BillerOutcome.CONFIRMED
    assert captured["publisher"] is publisher
