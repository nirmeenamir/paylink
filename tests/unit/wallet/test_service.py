from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.errors import BadRequestError, NotFoundError
from src.shared.models import AuditLog
from src.shared.money import Money
from src.wallet import list_entries_for_payment, service
from src.wallet.models import LedgerBucket, LedgerEntry, LedgerEntryType, Wallet
from src.wallet.schema import WalletResponse

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


async def _entries(db_session: AsyncSession, wallet_id) -> list[LedgerEntry]:
    result = await db_session.scalars(
        select(LedgerEntry).where(LedgerEntry.wallet_id == wallet_id)
    )
    return list(result.all())


async def _audit_logs(db_session: AsyncSession) -> list[AuditLog]:
    result = await db_session.scalars(
        select(AuditLog).order_by(AuditLog.created_at, AuditLog.id)
    )
    return list(result.all())


async def _seed_entry(
    db_session: AsyncSession,
    wallet_id,
    entry_type: LedgerEntryType,
    bucket: LedgerBucket,
    amount: str,
    *,
    payment_id=None,
    description: str | None = None,
    created_at: datetime | None = None,
) -> LedgerEntry:
    values = {}
    if created_at is not None:
        values["created_at"] = created_at
    entry = LedgerEntry(
        wallet_id=wallet_id,
        payment_id=payment_id,
        entry_type=entry_type,
        bucket=bucket,
        amount=Money(amount),
        description=description,
        **values,
    )
    db_session.add(entry)
    await db_session.commit()
    await db_session.refresh(entry)
    return entry


async def _seed_hold(
    db_session: AsyncSession,
    wallet_id,
    payment_id,
    total: str,
) -> tuple[LedgerEntry, LedgerEntry]:
    available = await _seed_entry(
        db_session,
        wallet_id,
        LedgerEntryType.HOLD,
        LedgerBucket.AVAILABLE,
        f"-{Money(total)}",
        payment_id=payment_id,
    )
    held = await _seed_entry(
        db_session,
        wallet_id,
        LedgerEntryType.HOLD,
        LedgerBucket.HELD,
        total,
        payment_id=payment_id,
    )
    return available, held


async def test_create_for_user_creates_wallet_when_user_has_none(
    db_session, user
):
    created = await service.create_for_user(db_session, user.id)

    assert created.user_id == user.id
    assert created.currency == "EGP"

    wallets = (
        await db_session.scalars(select(Wallet).where(Wallet.user_id == user.id))
    ).all()
    assert [wallet.id for wallet in wallets] == [created.id]


async def test_create_for_user_does_not_create_duplicate_wallet(
    db_session, wallet, user
):
    result = await service.create_for_user(db_session, user.id)

    assert result.id == wallet.id

    wallets = (
        await db_session.scalars(select(Wallet).where(Wallet.user_id == user.id))
    ).all()
    assert len(wallets) == 1
    assert wallets[0].id == wallet.id


async def test_get_by_user_id_returns_wallet(db_session, wallet, user):
    result = await service.get_by_user_id(db_session, user.id)

    assert result.id == wallet.id
    assert result.user_id == user.id


async def test_get_by_user_id_raises_when_user_has_no_wallet(db_session, user):
    with pytest.raises(NotFoundError):
        await service.get_by_user_id(db_session, user.id)


async def test_get_wallet_returns_balances_and_history(db_session, wallet):
    payment_id = uuid4()
    top_up = await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.TOPUP,
        LedgerBucket.AVAILABLE,
        "100.00",
    )
    hold_available = await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.HOLD,
        LedgerBucket.AVAILABLE,
        "-40.00",
        payment_id=payment_id,
    )
    hold_held = await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.HOLD,
        LedgerBucket.HELD,
        "40.00",
        payment_id=payment_id,
    )

    result = await service.get_wallet(db_session, wallet.user_id)

    assert isinstance(result, WalletResponse)
    assert result.id == wallet.id
    assert result.user_id == wallet.user_id
    assert result.currency == "EGP"
    assert result.available_balance == Money("60.00")
    assert result.held_balance == Money("40.00")
    assert {entry.id for entry in result.entries} == {
        top_up.id,
        hold_available.id,
        hold_held.id,
    }


async def test_get_wallet_returns_zero_balances_and_no_entries(
    db_session, wallet
):
    result = await service.get_wallet(db_session, wallet.user_id)

    assert result.available_balance == Money.zero()
    assert result.held_balance == Money.zero()
    assert result.entries == []


async def test_get_wallet_raises_when_user_has_no_wallet(db_session, user):
    with pytest.raises(NotFoundError):
        await service.get_wallet(db_session, user.id)


async def test_available_balance_is_zero_for_empty_wallet(db_session, wallet):
    result = await service.available_balance(db_session, wallet.id)

    assert result == Money.zero()


async def test_available_balance_sums_only_available_entries(db_session, wallet):
    payment_id = uuid4()
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.TOPUP,
        LedgerBucket.AVAILABLE,
        "100.00",
    )
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.HOLD,
        LedgerBucket.AVAILABLE,
        "-40.00",
        payment_id=payment_id,
    )
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.HOLD,
        LedgerBucket.HELD,
        "40.00",
        payment_id=payment_id,
    )
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.COMMISSION,
        LedgerBucket.AVAILABLE,
        "5.00",
    )

    result = await service.available_balance(db_session, wallet.id)

    assert result == Money("65.00")


async def test_available_balance_raises_when_wallet_does_not_exist(db_session):
    with pytest.raises(NotFoundError):
        await service.available_balance(db_session, uuid4())


async def test_held_balance_is_zero_for_empty_wallet(db_session, wallet):
    result = await service.held_balance(db_session, wallet.id)

    assert result == Money.zero()


async def test_held_balance_sums_only_held_entries(db_session, wallet):
    payment_id = uuid4()
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.TOPUP,
        LedgerBucket.AVAILABLE,
        "100.00",
    )
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.HOLD,
        LedgerBucket.HELD,
        "40.00",
        payment_id=payment_id,
    )
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.HOLD_RELEASE,
        LedgerBucket.HELD,
        "-10.00",
        payment_id=payment_id,
    )

    result = await service.held_balance(db_session, wallet.id)

    assert result == Money("30.00")


async def test_held_balance_raises_when_wallet_does_not_exist(db_session):
    with pytest.raises(NotFoundError):
        await service.held_balance(db_session, uuid4())


async def test_top_up_creates_available_ledger_entry(db_session, wallet):
    entry = await service.top_up(
        db_session,
        wallet.user_id,
        Money("50.00"),
        description="Cash top-up",
    )

    assert entry.id is not None
    assert entry.wallet_id == wallet.id
    assert entry.payment_id is None
    assert entry.entry_type is LedgerEntryType.TOPUP
    assert entry.bucket is LedgerBucket.AVAILABLE
    assert entry.amount == Money("50.00")
    assert entry.description == "Cash top-up"

    stored = await _entries(db_session, wallet.id)
    assert [item.id for item in stored] == [entry.id]

    logs = await _audit_logs(db_session)
    assert len(logs) == 1
    log = logs[0]
    assert log.action == "TOPUP"
    assert log.entity_type == "LedgerEntry"
    assert log.entity_id == entry.id
    assert log.actor_id == wallet.user_id
    assert log.reason == "Cash top-up"
    assert log.created_at is not None


@pytest.mark.parametrize("description", [None, "", "   "])
async def test_top_up_uses_a_default_audit_reason(
    db_session, wallet, description
):
    entry = await service.top_up(
        db_session,
        wallet.user_id,
        Money("50.00"),
        description=description,
    )

    logs = await _audit_logs(db_session)
    assert len(logs) == 1
    assert logs[0].entity_id == entry.id
    assert logs[0].reason == "Wallet top-up"


async def test_top_up_truncates_a_long_audit_reason(db_session, wallet):
    entry = await service.top_up(
        db_session,
        wallet.user_id,
        Money("50.00"),
        description="x" * 300,
    )

    logs = await _audit_logs(db_session)
    assert len(logs) == 1
    assert logs[0].entity_id == entry.id
    assert len(logs[0].reason) == 255
    assert logs[0].reason.endswith("...")


@pytest.mark.parametrize("amount", [Money("-0.01"), Money.zero()])
async def test_top_up_rejects_non_positive_amount(db_session, wallet, amount):
    with pytest.raises(BadRequestError):
        await service.top_up(db_session, wallet.user_id, amount)

    assert await _entries(db_session, wallet.id) == []
    assert await _audit_logs(db_session) == []


async def test_top_up_raises_when_user_has_no_wallet(db_session, user):
    with pytest.raises(NotFoundError):
        await service.top_up(db_session, user.id, Money("10.00"))

    assert await _audit_logs(db_session) == []


async def test_hold_creates_paired_entries_without_payment_record(
    db_session, wallet
):
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.TOPUP,
        LedgerBucket.AVAILABLE,
        "100.00",
    )
    payment_id = uuid4()

    entries = await service.hold(
        db_session,
        wallet.user_id,
        payment_id,
        Money("40.00"),
    )

    assert len(entries) == 2
    by_bucket = {entry.bucket: entry for entry in entries}
    assert set(by_bucket) == {LedgerBucket.AVAILABLE, LedgerBucket.HELD}
    assert by_bucket[LedgerBucket.AVAILABLE].entry_type is LedgerEntryType.HOLD
    assert by_bucket[LedgerBucket.AVAILABLE].amount == Money("-40.00")
    assert by_bucket[LedgerBucket.HELD].entry_type is LedgerEntryType.HOLD
    assert by_bucket[LedgerBucket.HELD].amount == Money("40.00")
    assert all(entry.payment_id == payment_id for entry in entries)

    stored_ids = {entry.id for entry in await _entries(db_session, wallet.id)}
    assert {entry.id for entry in entries} <= stored_ids


@pytest.mark.parametrize("total", [Money("-0.01"), Money.zero()])
async def test_hold_rejects_non_positive_total(db_session, wallet, total):
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.TOPUP,
        LedgerBucket.AVAILABLE,
        "100.00",
    )
    before = await _entries(db_session, wallet.id)

    with pytest.raises(BadRequestError):
        await service.hold(db_session, wallet.user_id, uuid4(), total)

    after = await _entries(db_session, wallet.id)
    assert [entry.id for entry in after] == [entry.id for entry in before]


async def test_hold_rejects_insufficient_available_balance(db_session, wallet):
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.TOPUP,
        LedgerBucket.AVAILABLE,
        "50.00",
    )
    before = await _entries(db_session, wallet.id)

    with pytest.raises(BadRequestError) as exc_info:
        await service.hold(db_session, wallet.user_id, uuid4(), Money("60.00"))

    assert exc_info.value.code == "INSUFFICIENT_FUNDS"
    after = await _entries(db_session, wallet.id)
    assert [entry.id for entry in after] == [entry.id for entry in before]


async def test_hold_raises_when_user_has_no_wallet(db_session, user):
    with pytest.raises(NotFoundError):
        await service.hold(db_session, user.id, uuid4(), Money("10.00"))


async def test_release_creates_hold_release_entries(db_session, wallet):
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.TOPUP,
        LedgerBucket.AVAILABLE,
        "100.00",
    )
    payment_id = uuid4()
    await _seed_hold(db_session, wallet.id, payment_id, "40.00")
    before = await _entries(db_session, wallet.id)

    entries = await service.release(
        db_session,
        wallet.user_id,
        payment_id,
        Money("40.00"),
    )

    assert len(entries) == 2
    by_bucket = {entry.bucket: entry for entry in entries}
    assert set(by_bucket) == {LedgerBucket.AVAILABLE, LedgerBucket.HELD}
    assert by_bucket[LedgerBucket.HELD].entry_type is LedgerEntryType.HOLD_RELEASE
    assert by_bucket[LedgerBucket.HELD].amount == Money("-40.00")
    assert (
        by_bucket[LedgerBucket.AVAILABLE].entry_type
        is LedgerEntryType.HOLD_RELEASE
    )
    assert by_bucket[LedgerBucket.AVAILABLE].amount == Money("40.00")
    assert all(entry.payment_id == payment_id for entry in entries)

    after_ids = {entry.id for entry in await _entries(db_session, wallet.id)}
    assert {entry.id for entry in before} < after_ids
    assert {entry.id for entry in entries} <= after_ids


@pytest.mark.parametrize("total", [Money("-0.01"), Money.zero()])
async def test_release_rejects_non_positive_total(db_session, wallet, total):
    payment_id = uuid4()
    await _seed_hold(db_session, wallet.id, payment_id, "40.00")
    before = await _entries(db_session, wallet.id)

    with pytest.raises(BadRequestError):
        await service.release(db_session, wallet.user_id, payment_id, total)

    after = await _entries(db_session, wallet.id)
    assert [entry.id for entry in after] == [entry.id for entry in before]


async def test_release_rejects_missing_hold(db_session, wallet):
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.TOPUP,
        LedgerBucket.AVAILABLE,
        "100.00",
    )
    before = await _entries(db_session, wallet.id)

    with pytest.raises(BadRequestError) as exc_info:
        await service.release(db_session, wallet.user_id, uuid4(), Money("40.00"))

    assert exc_info.value.code == "HOLD_NOT_FOUND"
    after = await _entries(db_session, wallet.id)
    assert [entry.id for entry in after] == [entry.id for entry in before]


async def test_release_raises_when_user_has_no_wallet(db_session, user):
    with pytest.raises(NotFoundError):
        await service.release(db_session, user.id, uuid4(), Money("10.00"))


async def test_charge_creates_charge_and_fee_income_entries(
    db_session, wallet
):
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.TOPUP,
        LedgerBucket.AVAILABLE,
        "100.00",
    )
    payment_id = uuid4()
    await _seed_hold(db_session, wallet.id, payment_id, "45.00")

    entries = await service.charge(
        db_session,
        wallet.user_id,
        payment_id,
        Money("45.00"),
        Money("42.50"),
        Money("2.50"),
    )

    assert len(entries) == 2
    by_type = {entry.entry_type: entry for entry in entries}
    assert set(by_type) == {LedgerEntryType.CHARGE, LedgerEntryType.FEE_INCOME}
    assert all(entry.bucket is LedgerBucket.HELD for entry in entries)
    assert all(entry.payment_id == payment_id for entry in entries)
    assert by_type[LedgerEntryType.CHARGE].amount == Money("-42.50")
    assert by_type[LedgerEntryType.FEE_INCOME].amount == Money("-2.50")

    stored_ids = {entry.id for entry in await _entries(db_session, wallet.id)}
    assert {entry.id for entry in entries} <= stored_ids


async def test_charge_allows_zero_fee(db_session, wallet):
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.TOPUP,
        LedgerBucket.AVAILABLE,
        "100.00",
    )
    payment_id = uuid4()
    await _seed_hold(db_session, wallet.id, payment_id, "40.00")

    entries = await service.charge(
        db_session,
        wallet.user_id,
        payment_id,
        Money("40.00"),
        Money("40.00"),
        Money.zero(),
    )

    charge_entries = [
        entry for entry in entries if entry.entry_type is LedgerEntryType.CHARGE
    ]
    assert len(charge_entries) == 1
    assert charge_entries[0].bucket is LedgerBucket.HELD
    assert charge_entries[0].amount == Money("-40.00")
    assert sum(entry.amount for entry in entries) == Money("-40.00")


@pytest.mark.parametrize(
    ("total", "amount", "fee_amount"),
    [
        (Money("-45.00"), Money("42.50"), Money("2.50")),
        (Money.zero(), Money("42.50"), Money("2.50")),
        (Money("45.00"), Money("-42.50"), Money("2.50")),
        (Money("45.00"), Money.zero(), Money("2.50")),
        (Money("45.00"), Money("42.50"), Money("-2.50")),
    ],
)
async def test_charge_rejects_invalid_amounts(
    db_session, wallet, total, amount, fee_amount
):
    payment_id = uuid4()
    await _seed_hold(db_session, wallet.id, payment_id, "45.00")
    before = await _entries(db_session, wallet.id)

    with pytest.raises(BadRequestError):
        await service.charge(
            db_session,
            wallet.user_id,
            payment_id,
            total,
            amount,
            fee_amount,
        )

    after = await _entries(db_session, wallet.id)
    assert [entry.id for entry in after] == [entry.id for entry in before]


async def test_charge_raises_when_user_has_no_wallet(db_session, user):
    with pytest.raises(NotFoundError):
        await service.charge(
            db_session,
            user.id,
            uuid4(),
            Money("45.00"),
            Money("42.50"),
            Money("2.50"),
        )


async def test_credit_commission_creates_commission_entry(db_session, wallet):
    payment_id = uuid4()

    entry = await service.credit_commission(
        db_session,
        wallet.user_id,
        payment_id,
        Money("1.00"),
    )

    assert entry.id is not None
    assert entry.wallet_id == wallet.id
    assert entry.payment_id == payment_id
    assert entry.entry_type is LedgerEntryType.COMMISSION
    assert entry.bucket is LedgerBucket.AVAILABLE
    assert entry.amount == Money("1.00")

    stored = await _entries(db_session, wallet.id)
    assert [item.id for item in stored] == [entry.id]


@pytest.mark.parametrize("amount", [Money("-0.01"), Money.zero()])
async def test_credit_commission_rejects_non_positive_amount(
    db_session, wallet, amount
):
    with pytest.raises(BadRequestError):
        await service.credit_commission(
            db_session,
            wallet.user_id,
            uuid4(),
            amount,
        )

    assert await _entries(db_session, wallet.id) == []


async def test_credit_commission_raises_when_user_has_no_wallet(db_session, user):
    with pytest.raises(NotFoundError):
        await service.credit_commission(
            db_session,
            user.id,
            uuid4(),
            Money("1.00"),
        )


async def test_credit_refund_creates_refund_entry(db_session, wallet):
    payment_id = uuid4()

    entry = await service.credit_refund(
        db_session,
        wallet.user_id,
        payment_id,
        Money("25.00"),
    )

    assert entry.id is not None
    assert entry.wallet_id == wallet.id
    assert entry.payment_id == payment_id
    assert entry.entry_type is LedgerEntryType.REFUND
    assert entry.bucket is LedgerBucket.AVAILABLE
    assert entry.amount == Money("25.00")

    stored = await _entries(db_session, wallet.id)
    assert [item.id for item in stored] == [entry.id]


@pytest.mark.parametrize("amount", [Money("-0.01"), Money.zero()])
async def test_credit_refund_rejects_non_positive_amount(
    db_session, wallet, amount
):
    with pytest.raises(BadRequestError):
        await service.credit_refund(
            db_session,
            wallet.user_id,
            uuid4(),
            amount,
        )

    assert await _entries(db_session, wallet.id) == []


async def test_credit_refund_raises_when_user_has_no_wallet(db_session, user):
    with pytest.raises(NotFoundError):
        await service.credit_refund(
            db_session,
            user.id,
            uuid4(),
            Money("25.00"),
        )


async def test_list_entries_for_payment_filters_and_orders(db_session, wallet):
    payment_id = uuid4()
    later = await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.CHARGE,
        LedgerBucket.HELD,
        "-100.00",
        payment_id=payment_id,
        created_at=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
    )
    earlier = await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.HOLD,
        LedgerBucket.HELD,
        "100.00",
        payment_id=payment_id,
        created_at=datetime(2026, 12, 18, 11, 0, tzinfo=UTC),
    )
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.HOLD,
        LedgerBucket.HELD,
        "200.00",
        payment_id=uuid4(),
        created_at=datetime(2026, 12, 18, 10, 0, tzinfo=UTC),
    )
    await _seed_entry(
        db_session,
        wallet.id,
        LedgerEntryType.TOPUP,
        LedgerBucket.AVAILABLE,
        "500.00",
        created_at=datetime(2026, 12, 18, 9, 0, tzinfo=UTC),
    )

    entries = await list_entries_for_payment(db_session, payment_id)

    assert [entry.id for entry in entries] == [earlier.id, later.id]
