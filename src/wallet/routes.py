from fastapi import APIRouter

from src.identity.dependency import CurrentUser, SessionDB

from .schema import LedgerEntryResponse, TopUpRequest, WalletResponse

wallet_router = APIRouter(prefix="/wallet", tags=["wallet"])


@wallet_router.get("/me")
async def read_wallet(
    token: CurrentUser,
    db: SessionDB,
) -> WalletResponse:
    raise NotImplementedError


@wallet_router.post("/topup", response_model=LedgerEntryResponse)
async def top_up_wallet(
    data: TopUpRequest,
    token: CurrentUser,
    db: SessionDB,
) -> LedgerEntryResponse:
    raise NotImplementedError


__all__ = ["wallet_router"]
