from fastapi import APIRouter

from src.identity.dependency import CurrentUser, SessionDB

from .schema import LedgerEntryResponse, TopUpRequest, WalletResponse
from .service import read_wallet as service_read_wallet
from .service import top_up_wallet as service_top_up_wallet

wallet_router = APIRouter(prefix="/api/wallet", tags=["wallet"])


@wallet_router.get("/me")
async def read_wallet(
    token: CurrentUser,
    db: SessionDB,
) -> WalletResponse:
    return await service_read_wallet(token, db)


@wallet_router.post("/topup", response_model=LedgerEntryResponse)
async def top_up_wallet(
    data: TopUpRequest,
    token: CurrentUser,
    db: SessionDB,
) -> LedgerEntryResponse:
    entry = await service_top_up_wallet(
        db, token, data.amount, description=data.description
    )
    await db.commit()
    return entry


__all__ = ["wallet_router"]
