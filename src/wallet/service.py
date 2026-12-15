from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.money import Money

from .models import LedgerEntry, Wallet
from .schema import WalletResponse


async def create_for_user(db: AsyncSession, user_id: UUID) -> Wallet:
    raise NotImplementedError


async def get_by_user_id(db: AsyncSession, user_id: UUID) -> Wallet:
    raise NotImplementedError


async def get_wallet(db: AsyncSession, user_id: UUID) -> WalletResponse:
    raise NotImplementedError


async def available_balance(db: AsyncSession, wallet_id: UUID) -> Money:
    raise NotImplementedError


async def held_balance(db: AsyncSession, wallet_id: UUID) -> Money:
    raise NotImplementedError


async def top_up(
    db: AsyncSession,
    user_id: UUID,
    amount: Money,
    *,
    description: str | None = None,
) -> LedgerEntry:
    raise NotImplementedError


async def hold(
    db: AsyncSession,
    user_id: UUID,
    payment_id: UUID,
    total: Money,
) -> list[LedgerEntry]:
    raise NotImplementedError


async def release(
    db: AsyncSession,
    user_id: UUID,
    payment_id: UUID,
    total: Money,
) -> list[LedgerEntry]:
    raise NotImplementedError


async def charge(
    db: AsyncSession,
    user_id: UUID,
    payment_id: UUID,
    total: Money,
    amount: Money,
    fee_amount: Money,
) -> list[LedgerEntry]:
    raise NotImplementedError


async def credit_commission(
    db: AsyncSession,
    user_id: UUID,
    payment_id: UUID,
    amount: Money,
) -> LedgerEntry:
    raise NotImplementedError


async def credit_refund(
    db: AsyncSession,
    user_id: UUID,
    payment_id: UUID,
    amount: Money,
) -> LedgerEntry:
    raise NotImplementedError


__all__ = [
    "available_balance",
    "charge",
    "create_for_user",
    "credit_commission",
    "credit_refund",
    "get_by_user_id",
    "get_wallet",
    "held_balance",
    "hold",
    "release",
    "top_up",
]
