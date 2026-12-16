from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.identity.security import decode_token
from src.shared.errors import BadRequestError, NotFoundError
from src.shared.money import Money

from .models import LedgerBucket, LedgerEntry, LedgerEntryType, Wallet
from .schema import LedgerEntryResponse, WalletResponse


def _require_positive(amount: Money, field: str) -> None:
    if amount <= Money.zero():
        raise BadRequestError(f"{field} must be positive")


def _require_non_negative(amount: Money, field: str) -> None:
    if amount < Money.zero():
        raise BadRequestError(f"{field} must not be negative")


def _new_entry(
    wallet_id: UUID,
    entry_type: LedgerEntryType,
    bucket: LedgerBucket,
    amount: Money,
    *,
    payment_id: UUID | None = None,
    description: str | None = None,
) -> LedgerEntry:
    return LedgerEntry(
        wallet_id=wallet_id,
        payment_id=payment_id,
        entry_type=entry_type,
        bucket=bucket,
        amount=amount,
        description=description,
    )


async def _save_entries(
    db: AsyncSession, entries: list[LedgerEntry]
) -> list[LedgerEntry]:
    db.add_all(entries)
    await db.flush()
    return entries


async def _wallet_by_user_id(db: AsyncSession, user_id: UUID) -> Wallet:
    wallet = await db.scalar(select(Wallet).where(Wallet.user_id == user_id))
    if wallet is None:
        raise NotFoundError("Wallet not found")
    return wallet


async def _wallet_by_id(db: AsyncSession, wallet_id: UUID) -> Wallet:
    wallet = await db.scalar(select(Wallet).where(Wallet.id == wallet_id))
    if wallet is None:
        raise NotFoundError("Wallet not found")
    return wallet


async def _balance(
    db: AsyncSession, wallet_id: UUID, bucket: LedgerBucket
) -> Money:
    await _wallet_by_id(db, wallet_id)
    total = await db.scalar(
        select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
            LedgerEntry.wallet_id == wallet_id,
            LedgerEntry.bucket == bucket,
        )
    )
    return Money(total if total is not None else 0)


async def create_for_user(db: AsyncSession, user_id: UUID) -> Wallet:
    wallet = await db.scalar(select(Wallet).where(Wallet.user_id == user_id))
    if wallet is not None:
        return wallet

    wallet = Wallet(user_id=user_id, currency="EGP")
    db.add(wallet)
    await db.flush()
    return wallet


async def get_by_user_id(db: AsyncSession, user_id: UUID) -> Wallet:
    return await _wallet_by_user_id(db, user_id)


async def get_wallet(db: AsyncSession, user_id: UUID) -> WalletResponse:
    wallet = await _wallet_by_user_id(db, user_id)
    entries = (
        await db.scalars(
            select(LedgerEntry).where(LedgerEntry.wallet_id == wallet.id)
        )
    ).all()

    return WalletResponse(
        id=wallet.id,
        user_id=wallet.user_id,
        currency=wallet.currency,
        available_balance=await available_balance(db, wallet.id),
        held_balance=await held_balance(db, wallet.id),
        entries=[LedgerEntryResponse.model_validate(entry) for entry in entries],
    )


async def read_wallet(token: str, db: AsyncSession) -> WalletResponse:
    payload = decode_token(token)
    id = UUID(payload["sub"])
    return await get_wallet(db, id)


async def available_balance(db: AsyncSession, wallet_id: UUID) -> Money:
    return await _balance(db, wallet_id, LedgerBucket.AVAILABLE)


async def held_balance(db: AsyncSession, wallet_id: UUID) -> Money:
    return await _balance(db, wallet_id, LedgerBucket.HELD)


async def top_up(
    db: AsyncSession,
    user_id: UUID,
    amount: Money,
    *,
    description: str | None = None,
) -> LedgerEntry:
    _require_positive(amount, "amount")
    wallet = await _wallet_by_user_id(db, user_id)
    entry = _new_entry(
        wallet.id,
        LedgerEntryType.TOPUP,
        LedgerBucket.AVAILABLE,
        amount,
        description=description,
    )
    await _save_entries(db, [entry])
    return entry


async def top_up_wallet(
    db: AsyncSession,
    token: str,
    amount: Money,
    *,
    description: str | None = None,
) -> LedgerEntry:
    payload = decode_token(token)
    id = UUID(payload["sub"])
    return await top_up(db, id, amount, description)


async def hold(
    db: AsyncSession,
    user_id: UUID,
    payment_id: UUID,
    total: Money,
) -> list[LedgerEntry]:
    _require_positive(total, "total")
    wallet = await _wallet_by_user_id(db, user_id)
    if await available_balance(db, wallet.id) < total:
        raise BadRequestError(
            "Insufficient available balance",
            code="INSUFFICIENT_FUNDS",
        )

    entries = [
        _new_entry(
            wallet.id,
            LedgerEntryType.HOLD,
            LedgerBucket.AVAILABLE,
            -total,
            payment_id=payment_id,
        ),
        _new_entry(
            wallet.id,
            LedgerEntryType.HOLD,
            LedgerBucket.HELD,
            total,
            payment_id=payment_id,
        ),
    ]
    return await _save_entries(db, entries)


async def release(
    db: AsyncSession,
    user_id: UUID,
    payment_id: UUID,
    total: Money,
) -> list[LedgerEntry]:
    _require_positive(total, "total")
    wallet = await _wallet_by_user_id(db, user_id)
    hold_id = await db.scalar(
        select(LedgerEntry.id)
        .where(
            LedgerEntry.wallet_id == wallet.id,
            LedgerEntry.payment_id == payment_id,
            LedgerEntry.entry_type == LedgerEntryType.HOLD,
        )
        .limit(1)
    )
    if hold_id is None:
        raise BadRequestError("Hold not found", code="HOLD_NOT_FOUND")

    entries = [
        _new_entry(
            wallet.id,
            LedgerEntryType.HOLD_RELEASE,
            LedgerBucket.HELD,
            -total,
            payment_id=payment_id,
        ),
        _new_entry(
            wallet.id,
            LedgerEntryType.HOLD_RELEASE,
            LedgerBucket.AVAILABLE,
            total,
            payment_id=payment_id,
        ),
    ]
    return await _save_entries(db, entries)


async def charge(
    db: AsyncSession,
    user_id: UUID,
    payment_id: UUID,
    total: Money,
    amount: Money,
    fee_amount: Money,
) -> list[LedgerEntry]:
    _require_positive(total, "total")
    _require_positive(amount, "amount")
    _require_non_negative(fee_amount, "fee_amount")
    wallet = await _wallet_by_user_id(db, user_id)

    entries = [
        _new_entry(
            wallet.id,
            LedgerEntryType.CHARGE,
            LedgerBucket.HELD,
            -amount,
            payment_id=payment_id,
        ),
        _new_entry(
            wallet.id,
            LedgerEntryType.FEE_INCOME,
            LedgerBucket.HELD,
            -fee_amount,
            payment_id=payment_id,
        ),
    ]
    return await _save_entries(db, entries)


async def credit_commission(
    db: AsyncSession,
    user_id: UUID,
    payment_id: UUID,
    amount: Money,
) -> LedgerEntry:
    _require_positive(amount, "amount")
    wallet = await _wallet_by_user_id(db, user_id)
    entry = _new_entry(
        wallet.id,
        LedgerEntryType.COMMISSION,
        LedgerBucket.AVAILABLE,
        amount,
        payment_id=payment_id,
    )
    await _save_entries(db, [entry])
    return entry


async def credit_refund(
    db: AsyncSession,
    user_id: UUID,
    payment_id: UUID,
    amount: Money,
) -> LedgerEntry:
    _require_positive(amount, "amount")
    wallet = await _wallet_by_user_id(db, user_id)
    entry = _new_entry(
        wallet.id,
        LedgerEntryType.REFUND,
        LedgerBucket.AVAILABLE,
        amount,
        payment_id=payment_id,
    )
    await _save_entries(db, [entry])
    return entry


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
