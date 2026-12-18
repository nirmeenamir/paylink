import pytest

pytestmark = pytest.mark.integration


def test_payment_and_wallet_routes_are_mounted() -> None:
    from src.main import app

    paths = app.openapi()["paths"]
    assert {
        "/api/payments",
        "/api/payments/{payment_id}",
        "/api/wallet/me",
        "/api/wallet/topup",
        "/api/billers/{biller_code}/services/{service_id}/inquiry",
    } <= paths.keys()
