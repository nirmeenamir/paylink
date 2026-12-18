"""Wallet operations for PostgreSQL READ COMMITTED.

Use a separate AsyncSession per request. The caller commits or rolls back.
All ledger writers must take the wallet lock before checking ledger state.
For multi-wallet operations, acquire all locks in consistent user_id order.
"""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.identity.security import decode_token
from src.shared.audit import AuditLogService
from src.shared.errors import BadRequestError, ConflictError, NotFoundError
from src.shared.money import Money

from .models import LedgerBucket, LedgerEntry, LedgerEntryType, Wallet
from .schema import LedgerEntryResponse, WalletResponse


def _as_money(value: Money | Decimal | int) -> Money:
    return value if isinstance(value, Money) else Money(value)


def _require_positive(amount: Money, field: str) -> None:
    if amount <= Money.zero():
        raise BadRequestError(f"{field} must be positive")


def _audit_reason(description: str | None) -> str:
    reason = description.strip() if description is not None else ""
    if not reason:
        return "Wallet top-up"
    if len(reason) <= 255:
        return reason
    return f"{reason[:252]}..."


async def _wallet_by_user_id(
    db: AsyncSession, user_id: UUID, *, lock: bool = False
) -> Wallet:
    stmt = select(Wallet).where(Wallet.user_id == user_id)
    if lock:
        stmt = stmt.with_for_update(of=Wallet)
    wallet = await db.scalar(stmt)
    if wallet is None:
        raise NotFoundError("Wallet not found")
    return wallet


async def create_for_user(db: AsyncSession, user_id: UUID) -> Wallet:
    # A missing wallet cannot be locked. Requires UNIQUE(wallets.user_id).
    await db.execute(
        insert(Wallet)
        .values(user_id=user_id, currency="EGP")
        .on_conflict_do_nothing(index_elements=[Wallet.user_id])
    )
    return await _wallet_by_user_id(db, user_id)


async def get_by_user_id(db: AsyncSession, user_id: UUID) -> Wallet:
    return await _wallet_by_user_id(db, user_id)


async def get_wallet(db: AsyncSession, user_id: UUID) -> WalletResponse:
    wallet = await _wallet_by_user_id(db, user_id)
    entries = (
        await db.scalars(select(LedgerEntry).where(LedgerEntry.wallet_id == wallet.id))
    ).all()
    # The list and both balances reflect the same statement snapshot.
    balances = {LedgerBucket.AVAILABLE: Money.zero(), LedgerBucket.HELD: Money.zero()}
    for entry in entries:
        balances[entry.bucket] += _as_money(entry.amount)
    return WalletResponse(
        id=wallet.id,
        user_id=wallet.user_id,
        currency=wallet.currency,
        available_balance=balances[LedgerBucket.AVAILABLE],
        held_balance=balances[LedgerBucket.HELD],
        entries=[LedgerEntryResponse.model_validate(entry) for entry in entries],
    )


async def read_wallet(token: str, db: AsyncSession) -> WalletResponse:
    return await get_wallet(db, UUID(decode_token(token)["sub"]))


async def _balance(db: AsyncSession, wallet_id: UUID, bucket: LedgerBucket) -> Money:
    total = await db.scalar(
        select(func.coalesce(func.sum(LedgerEntry.amount), 0))
        .select_from(Wallet)
        .outerjoin(
            LedgerEntry,
            (LedgerEntry.wallet_id == Wallet.id) & (LedgerEntry.bucket == bucket),
        )
        .where(Wallet.id == wallet_id)
        .group_by(Wallet.id)
    )
    if total is None:
        raise NotFoundError("Wallet not found")
    return _as_money(total)


async def available_balance(db: AsyncSession, wallet_id: UUID) -> Money:
    return await _balance(db, wallet_id, LedgerBucket.AVAILABLE)


async def held_balance(db: AsyncSession, wallet_id: UUID) -> Money:
    return await _balance(db, wallet_id, LedgerBucket.HELD)


async def _save_entries(
    db: AsyncSession, entries: list[LedgerEntry]
) -> list[LedgerEntry]:
    db.add_all(entries)
    await db.flush()
    return entries


async def top_up(
    db: AsyncSession, user_id: UUID, amount: Money, *, description: str | None = None
) -> LedgerEntry:
    _require_positive(amount, "amount")
    wallet = await _wallet_by_user_id(db, user_id, lock=True)
    entry = LedgerEntry(
        wallet_id=wallet.id,
        entry_type=LedgerEntryType.TOPUP,
        bucket=LedgerBucket.AVAILABLE,
        amount=amount,
        description=description,
    )
    await _save_entries(db, [entry])
    await AuditLogService(db).record(
        action="TOPUP",
        entity_type="LedgerEntry",
        entity_id=entry.id,
        actor_id=user_id,
        reason=_audit_reason(description),
    )
    return entry


async def top_up_wallet(
    db: AsyncSession, token: str, amount: Money, *, description: str | None = None
) -> LedgerEntry:
    return await top_up(
        db, UUID(decode_token(token)["sub"]), amount, description=description
    )


async def list_entries_for_payment(
    db: AsyncSession, payment_id: UUID
) -> list[LedgerEntry]:
    result = await db.scalars(
        select(LedgerEntry)
        .where(LedgerEntry.payment_id == payment_id)
        .order_by(LedgerEntry.created_at.asc(), LedgerEntry.id.asc())
    )
    return list(result.all())


async def _post_payment_entries(
    db: AsyncSession,
    user_id: UUID,
    payment_id: UUID,
    lines: list[tuple[LedgerEntryType, LedgerBucket, Money]],
) -> list[LedgerEntry]:
    """One full operation of each kind per wallet and payment."""
    wallet = await _wallet_by_user_id(db, user_id, lock=True)
    # Keep this query separate from SELECT FOR UPDATE so a waiting writer
    # sees the previous writer's committed entries under READ COMMITTED.
    history = (
        await db.scalars(
            select(LedgerEntry).where(
                LedgerEntry.wallet_id == wallet.id, LedgerEntry.payment_id == payment_id
            )
        )
    ).all()
    types = {kind for kind, _, _ in lines}
    prior = [e for e in history if e.entry_type in types]
    if prior:
        indexed = {(e.entry_type, e.bucket): e for e in prior}
        if len(prior) != len(lines) or any(
            (kind, bucket) not in indexed
            or _as_money(indexed[kind, bucket].amount) != value
            for kind, bucket, value in lines
        ):
            raise ConflictError(
                "Payment operation differs from existing ledger entries",
                code="LEDGER_CONFLICT",
            )
        return [indexed[kind, bucket] for kind, bucket, _ in lines]

    operation = lines[0][0]
    if operation == LedgerEntryType.HOLD:
        if await available_balance(db, wallet.id) < -lines[0][2]:
            raise BadRequestError(
                "Insufficient available balance", code="INSUFFICIENT_FUNDS"
            )
    elif operation in (LedgerEntryType.HOLD_RELEASE, LedgerEntryType.CHARGE):
        if not any(e.entry_type == LedgerEntryType.HOLD for e in history):
            raise BadRequestError("Hold not found", code="HOLD_NOT_FOUND")
        remaining = Money.zero()
        for entry in history:
            if entry.bucket == LedgerBucket.HELD:
                remaining += _as_money(entry.amount)
        if remaining <= Money.zero():
            raise ConflictError("Hold already settled", code="HOLD_ALREADY_SETTLED")
        for _, bucket, value in lines:
            if bucket == LedgerBucket.HELD:
                remaining += value
        if remaining != Money.zero():
            raise BadRequestError(
                "Amount must match the full hold", code="HOLD_AMOUNT_MISMATCH"
            )

    return await _save_entries(
        db,
        [
            LedgerEntry(
                wallet_id=wallet.id,
                payment_id=payment_id,
                entry_type=kind,
                bucket=bucket,
                amount=value,
            )
            for kind, bucket, value in lines
        ],
    )


async def hold(
    db: AsyncSession, user_id: UUID, payment_id: UUID, total: Money
) -> list[LedgerEntry]:
    _require_positive(total, "total")
    return await _post_payment_entries(
        db,
        user_id,
        payment_id,
        [
            (LedgerEntryType.HOLD, LedgerBucket.AVAILABLE, -total),
            (LedgerEntryType.HOLD, LedgerBucket.HELD, total),
        ],
    )


async def release(
    db: AsyncSession, user_id: UUID, payment_id: UUID, total: Money
) -> list[LedgerEntry]:
    _require_positive(total, "total")
    return await _post_payment_entries(
        db,
        user_id,
        payment_id,
        [
            (LedgerEntryType.HOLD_RELEASE, LedgerBucket.HELD, -total),
            (LedgerEntryType.HOLD_RELEASE, LedgerBucket.AVAILABLE, total),
        ],
    )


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
    if fee_amount < Money.zero():
        raise BadRequestError("fee_amount must not be negative")
    if amount + fee_amount != total:
        raise BadRequestError("Total must equal amount plus fee", code="INVALID_TOTAL")
    return await _post_payment_entries(
        db,
        user_id,
        payment_id,
        [
            (LedgerEntryType.CHARGE, LedgerBucket.HELD, -amount),
            (LedgerEntryType.FEE_INCOME, LedgerBucket.HELD, -fee_amount),
        ],
    )


async def credit_commission(
    db: AsyncSession, user_id: UUID, payment_id: UUID, amount: Money
) -> LedgerEntry:
    _require_positive(amount, "amount")
    entries = await _post_payment_entries(
        db,
        user_id,
        payment_id,
        [(LedgerEntryType.COMMISSION, LedgerBucket.AVAILABLE, amount)],
    )
    return entries[0]


async def credit_refund(
    db: AsyncSession, user_id: UUID, payment_id: UUID, amount: Money
) -> LedgerEntry:
    _require_positive(amount, "amount")
    entries = await _post_payment_entries(
        db,
        user_id,
        payment_id,
        [(LedgerEntryType.REFUND, LedgerBucket.AVAILABLE, amount)],
    )
    return entries[0]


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
    "list_entries_for_payment",
    "read_wallet",
    "release",
    "top_up",
    "top_up_wallet",
]
