from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.biller_catalog.models import BillerModel, BillerServiceModel
from src.identity.models import User
from src.payment.events import PaymentFailed
from src.payment.models import Payment, PaymentStatus
from src.reconciliation.adapters.payment import (
    SqlPaymentDirectory,
    SqlPaymentResolver,
)
from src.reconciliation.domain import UNKNOWN_NOT_SETTLED
from src.reconciliation.models import ReconciliationDifferenceRecord
from src.reconciliation.repository import SqlReconciliationRepository
from src.reconciliation.service import ReconciliationService
from src.shared.money import Money
from src.wallet.service import create_for_user, get_wallet, hold, top_up

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


class RecordingPublisher:
    def __init__(self) -> None:
        self.events = []

    async def publish(self, event) -> None:
        self.events.append(event)


async def test_unsettled_unknown_is_refunded_through_payment_service(
    reconciliation_session: AsyncSession,
) -> None:
    session = reconciliation_session
    token = uuid4().hex
    user = User(
        full_name="Unsettled Payment",
        phone=f"015{token[:8]}",
        email=f"unsettled-{token}@example.com",
        password_hash="not-used",
    )
    session.add(user)
    await session.flush()
    biller = BillerModel(code=f"EC{token[:8].upper()}", name="ElectroCo", protocol="REST")
    session.add(biller)
    await session.flush()
    service = BillerServiceModel(
        biller_id=biller.id,
        name="Electricity",
        min_amount=Money("1.00"),
        max_amount=Money("10000.00"),
    )
    session.add(service)
    await session.flush()
    payment = Payment(
        reference=f"PL-{token}",
        idempotency_key=f"idem-{token}",
        customer_id=user.id,
        service_id=service.id,
        bill_reference=f"BILL-{token}",
        amount=Money("80.00"),
        fee_amount=Money("2.50"),
        total_amount=Money("82.50"),
        state=PaymentStatus.UNKNOWN,
        created_at=datetime.now(UTC),
    )
    session.add(payment)
    await session.flush()
    await create_for_user(session, user.id)
    await top_up(session, user.id, Money("1000.00"))
    await hold(session, user.id, payment.id, Money("82.50"))
    await session.commit()

    publisher = RecordingPublisher()
    service_layer = ReconciliationService(
        directory=SqlPaymentDirectory(session),
        resolver=SqlPaymentResolver(session, publisher=publisher),
        repository=SqlReconciliationRepository(session),
    )
    day = datetime.now(UTC).date()
    report = await service_layer.run(
        biller.code,
        day,
        "biller_code,biller_transaction_id,reference,amount,status,paid_at\n",
    )
    await session.commit()

    await session.refresh(payment)
    wallet = await get_wallet(session, user.id)
    difference = await session.scalar(
        select(ReconciliationDifferenceRecord).where(
            ReconciliationDifferenceRecord.report_id == report.report_id,
            ReconciliationDifferenceRecord.difference_type == UNKNOWN_NOT_SETTLED,
        )
    )
    assert payment.state == PaymentStatus.REFUNDED
    assert wallet.available_balance == Money("1000.00")
    assert wallet.held_balance == Money.zero()
    assert difference is not None
    assert len(publisher.events) == 1
    assert isinstance(publisher.events[0], PaymentFailed)
