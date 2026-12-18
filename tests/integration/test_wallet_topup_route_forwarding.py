from unittest.mock import AsyncMock, Mock

import pytest

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_wallet_topup_route_passes_description_by_keyword(monkeypatch) -> None:
    from src.shared.money import Money
    from src.wallet import routes
    from src.wallet.schema import TopUpRequest

    calls = Mock()

    async def top_up_service(
        db, token: str, amount: Money, *, description: str | None = None
    ) -> str:
        calls(db, token, amount, description=description)
        return "created"

    monkeypatch.setattr(routes, "service_top_up_wallet", top_up_service)
    db = AsyncMock()

    result = await routes.top_up_wallet(
        TopUpRequest(amount=Money("50.00"), description="Load funding"),
        "test-token",
        db,
    )

    assert result == "created"
    db.commit.assert_awaited_once_with()
    calls.assert_called_once_with(
        db,
        "test-token",
        Money("50.00"),
        description="Load funding",
    )
