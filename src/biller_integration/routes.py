

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.biller_integration.factory import build_default_factory
from src.biller_integration.ports import PaymentCallbackPort
from src.identity.dependency import SessionDB
from src.payment.ports.biller import BillerAdapter, BillerResult
from src.payment.services.processing import apply_biller_result

callback_router = APIRouter(prefix="/callbacks", tags=["billers"])


def get_topupnet_adapter() -> BillerAdapter:
    """The TopUpNet adapter built from configuration (overridable in tests)."""
    return build_default_factory().get("TOPUPNET")


class _PaymentServiceCallback:
    """Calls Payment's public service with the request's database session."""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def apply_biller_result(self, reference: str, result: BillerResult) -> Any:
        return await apply_biller_result(self._db, reference, result)


def get_payment_callback_handler(db: SessionDB) -> PaymentCallbackPort:
    """How the endpoint reaches Payment (overridable in tests)."""
    return _PaymentServiceCallback(db)


Adapter = Depends(get_topupnet_adapter)
Payment = Depends(get_payment_callback_handler)


@callback_router.post("/topupnet")
async def topupnet_callback(
    payload: dict[str, Any],
    db: SessionDB,
    adapter: BillerAdapter = Adapter,
    payment: PaymentCallbackPort = Payment,
) -> dict[str, str]:
    callback = adapter.parse_callback(payload)
    result = BillerResult(
        outcome=callback.outcome,
        biller_transaction_id=callback.biller_transaction_id,
        error_code=callback.error_code,
    )
    await payment.apply_biller_result(callback.reference, result)
    await db.commit()
    return {"status": "received"}


__all__ = [
    "callback_router",
    "get_payment_callback_handler",
    "get_topupnet_adapter",
]
