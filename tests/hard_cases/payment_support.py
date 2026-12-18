"""Shared PostgreSQL setup helpers for the payment hard cases."""

from __future__ import annotations

import asyncio
from uuid import UUID

import httpx2 as httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.biller_catalog.models import (
    BillerModel,
    BillerServiceModel,
    ServiceFieldModel,
)
from src.fees.models import FeeRuleModel, FeeType
from src.identity.security import create_token
from src.payment.models import Payment
from src.payment.schema import PaymentCreateRequest
from src.shared.money import Money
from src.wallet.models import LedgerEntry
from src.wallet.schema import LedgerEntryResponse
from src.wallet.service import get_wallet


async def noop_sleep(seconds: float) -> None:
    return None


class TimeoutTransport(httpx.AsyncBaseTransport):
    """Enforce a timeout around an ASGI transport.

    ``httpx.ASGITransport`` awaits the app directly and ignores the client
    timeout, so a delayed mock response would otherwise be treated as a late
    success instead of a timeout.
    """

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport,
        *,
        timeout: float,
    ) -> None:
        self._transport = transport
        self._timeout = timeout

    async def handle_async_request(
        self, request: httpx.Request
    ) -> httpx.Response:
        try:
            return await asyncio.wait_for(
                self._transport.handle_async_request(request),
                timeout=self._timeout,
            )
        except TimeoutError as exc:
            raise httpx.ReadTimeout(
                "Biller did not answer in time",
                request=request,
            ) from exc


async def seed_biller_service(
    factory: async_sessionmaker[AsyncSession],
    *,
    code: str,
    name: str,
    field_name: str,
    protocol: str = "REST",
    fee: str = "2.50",
    min_amount: str = "1.00",
    max_amount: str = "10000.00",
) -> UUID:
    async with factory.begin() as session:
        biller = BillerModel(code=code, name=name, protocol=protocol)
        session.add(biller)
        await session.flush()
        service = BillerServiceModel(
            biller_id=biller.id,
            name=name,
            min_amount=Money(min_amount),
            max_amount=Money(max_amount),
        )
        session.add(service)
        await session.flush()
        session.add(
            ServiceFieldModel(
                service_id=service.id,
                field_name=field_name,
                field_label=field_name,
                is_required=True,
            )
        )
        session.add(
            FeeRuleModel(
                service_id=service.id,
                fee_type=FeeType.FIXED,
                fixed_amount=Money(fee),
            )
        )
        return service.id


def payment_request(
    service_id: UUID,
    *,
    idempotency_key: str = "idem-1",
    bill_reference: str = "BILL-1",
    fields: dict[str, str] | None = None,
    amount: str = "350.00",
) -> PaymentCreateRequest:
    return PaymentCreateRequest(
        idempotency_key=idempotency_key,
        service_id=service_id,
        bill_reference=bill_reference,
        fields=fields or {},
        amount=Money(amount),
    )


def token_for(user) -> str:
    return create_token(user.id, user.role)


async def count_payments(
    factory: async_sessionmaker[AsyncSession], customer_id: UUID
) -> int:
    async with factory() as session:
        result = await session.scalar(
            select(func.count())
            .select_from(Payment)
            .where(Payment.customer_id == customer_id)
        )
        return int(result or 0)


async def wallet_entries(
    factory: async_sessionmaker[AsyncSession], user_id: UUID
) -> list[LedgerEntryResponse]:
    async with factory() as session:
        wallet = await get_wallet(session, user_id)
        return wallet.entries


async def wallet_balances(
    factory: async_sessionmaker[AsyncSession], user_id: UUID
) -> tuple[Money, Money]:
    async with factory() as session:
        wallet = await get_wallet(session, user_id)
        return wallet.available_balance, wallet.held_balance


async def ledger_rows(
    factory: async_sessionmaker[AsyncSession], payment_id: UUID
) -> list[LedgerEntry]:
    async with factory() as session:
        rows = await session.scalars(
            select(LedgerEntry).where(LedgerEntry.payment_id == payment_id)
        )
        return list(rows)

