from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.core.database import get_session
from src.shared.error_handlers import register_error_handlers
from src.shared.money import Money
from src.wallet import routes as wallet_routes
from src.wallet.models import LedgerBucket, LedgerEntryType
from src.wallet.routes import wallet_router
from src.wallet.schema import LedgerEntryResponse

pytestmark = pytest.mark.unit


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


@pytest.fixture
def fake_session() -> FakeSession:
    return FakeSession()


@pytest.fixture
def client(fake_session: FakeSession) -> Iterator[TestClient]:
    async def override_session() -> AsyncIterator[FakeSession]:
        yield fake_session

    app = FastAPI()
    register_error_handlers(app)
    app.include_router(wallet_router)
    app.dependency_overrides[get_session] = override_session
    with TestClient(app) as test_client:
        yield test_client


def test_top_up_commits_the_transaction(client, fake_session, monkeypatch):
    entry = LedgerEntryResponse(
        id=uuid4(),
        wallet_id=uuid4(),
        payment_id=None,
        entry_type=LedgerEntryType.TOPUP,
        bucket=LedgerBucket.AVAILABLE,
        amount=Money("50.00"),
        description="Cash top-up",
        created_at=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
    )
    calls = []

    async def fake_top_up(db, token, amount, *, description=None):
        calls.append((db, token, amount, description))
        return entry

    monkeypatch.setattr(wallet_routes, "service_top_up_wallet", fake_top_up)
    response = client.post(
        "/api/wallet/topup",
        headers={"Authorization": "Bearer test-token"},
        json={"amount": "50.00", "description": "Cash top-up"},
    )

    assert response.status_code == 200
    assert response.json()["id"] == str(entry.id)
    assert response.json()["entry_type"] == "TOPUP"
    assert fake_session.commits == 1
    assert calls[0][0] is fake_session
    assert calls[0][1] == "test-token"
    assert calls[0][2] == Money("50.00")
    assert calls[0][3] == "Cash top-up"
