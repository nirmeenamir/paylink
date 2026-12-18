"""Unknown payment outcomes against the real ElectroCo mock (mock-contracts §10).

Covers the "recorded" paths (the biller recorded the payment and the status
query resolves it), the "not recorded" path (``drop_request``), and the path
where even the status query fails and the payment stays Unknown.
"""

from __future__ import annotations

import httpx2 as httpx
import pytest

from mocks.electroco.app import create_app
from src.biller_integration.electroco import ElectroCoAdapter
from src.fees import build_fee_service
from src.identity.models import UserRole
from src.identity.security import create_token
from src.payment.events import PaymentCompleted, PaymentFailed
from src.payment.models import PaymentStatus
from src.payment.ports.biller import BillerOutcome
from src.payment.schema import PaymentCreateRequest
from src.payment.services.initiation import create_payment
from src.payment.services.processing import apply_biller_result
from src.shared.money import Money
from src.wallet.service import available_balance, get_by_user_id
from tests.fakes.payment import FakeBillerProvider, ScriptedFraudChain

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

BASE_URL = "http://electroco-mock:9001"


async def _noop_sleep(seconds: float) -> None:
    return None


async def _set_mode(app, payload: dict[str, object]) -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=BASE_URL,
    ) as client:
        response = await client.post("/_control/behavior", json=payload)
        assert response.status_code == 200


def _provider(app) -> tuple[FakeBillerProvider, ElectroCoAdapter]:
    adapter = ElectroCoAdapter(
        BASE_URL,
        timeout=10.0,
        transport=httpx.ASGITransport(app=app),
    )
    return FakeBillerProvider({"ELECTROCO": adapter}), adapter


async def _create_unknown_payment(
    db_session,
    customer,
    payment_service,
    provider,
    clock,
    audit_log,
    publisher,
) -> object:
    return await create_payment(
        db_session,
        create_token(customer.id, UserRole.CUSTOMER),
        PaymentCreateRequest(
            idempotency_key="idem-unknown",
            service_id=payment_service.id,
            bill_reference="EC-BILL-0001",
            fields={"meter_number": "10000001"},
            amount=Money("350.00"),
        ),
        biller_provider=provider,
        publisher=publisher,
        clock=clock,
        fee_service=build_fee_service(db_session),
        fraud_chain=ScriptedFraudChain(),
        audit_log=audit_log,
    )


async def _apply(db_session, payment, result, clock, audit_log, publisher):
    return await apply_biller_result(
        db_session,
        payment.reference,
        result,
        publisher=publisher,
        clock=clock,
        fee_service=build_fee_service(db_session),
        audit_log=audit_log,
    )


async def test_recorded_paid_is_completed_after_late_confirmation(
    db_session,
    funded_customer,
    electricity_service,
    clock,
    audit_log,
    publisher,
):
    customer = await funded_customer("1000.00")
    app = create_app(sleep=_noop_sleep)
    await _set_mode(app, {"mode": "drop_response", "recorded_result": "paid"})
    provider, adapter = _provider(app)

    payment = await _create_unknown_payment(
        db_session, customer, electricity_service, provider, clock, audit_log, publisher
    )
    assert payment.state is PaymentStatus.UNKNOWN

    status = await adapter.query_payment(payment.reference)
    assert status.outcome is BillerOutcome.CONFIRMED

    applied = await _apply(
        db_session, payment, status, clock, audit_log, publisher
    )

    assert applied.state is PaymentStatus.COMPLETED
    wallet = await get_by_user_id(db_session, customer.id)
    assert await available_balance(db_session, wallet.id) == Money("647.50")
    assert any(isinstance(event, PaymentCompleted) for event in publisher.published)


async def test_recorded_refused_is_refunded_after_late_refusal(
    db_session,
    funded_customer,
    electricity_service,
    clock,
    audit_log,
    publisher,
):
    customer = await funded_customer("1000.00")
    app = create_app(sleep=_noop_sleep)
    await _set_mode(app, {"mode": "drop_response", "recorded_result": "refused"})
    provider, adapter = _provider(app)

    payment = await _create_unknown_payment(
        db_session, customer, electricity_service, provider, clock, audit_log, publisher
    )
    assert payment.state is PaymentStatus.UNKNOWN

    status = await adapter.query_payment(payment.reference)
    assert status.outcome is BillerOutcome.REFUSED

    applied = await _apply(
        db_session, payment, status, clock, audit_log, publisher
    )

    assert applied.state is PaymentStatus.REFUNDED
    wallet = await get_by_user_id(db_session, customer.id)
    assert await available_balance(db_session, wallet.id) == Money("1000.00")
    assert any(isinstance(event, PaymentFailed) for event in publisher.published)


async def test_not_recorded_is_refunded_when_status_query_says_not_found(
    db_session,
    funded_customer,
    electricity_service,
    clock,
    audit_log,
    publisher,
):
    customer = await funded_customer("1000.00")
    app = create_app(sleep=_noop_sleep)
    await _set_mode(app, {"mode": "drop_request"})
    provider, adapter = _provider(app)

    payment = await _create_unknown_payment(
        db_session, customer, electricity_service, provider, clock, audit_log, publisher
    )
    assert payment.state is PaymentStatus.UNKNOWN

    status = await adapter.query_payment(payment.reference)
    assert status.outcome is BillerOutcome.NOT_FOUND

    applied = await _apply(
        db_session, payment, status, clock, audit_log, publisher
    )

    assert applied.state is PaymentStatus.REFUNDED
    wallet = await get_by_user_id(db_session, customer.id)
    assert await available_balance(db_session, wallet.id) == Money("1000.00")


async def test_unknown_stays_unknown_when_status_query_fails(
    db_session,
    funded_customer,
    electricity_service,
    clock,
    audit_log,
    publisher,
):
    customer = await funded_customer("1000.00")
    app = create_app(sleep=_noop_sleep)
    await _set_mode(app, {"mode": "drop_response", "recorded_result": "paid"})
    provider, adapter = _provider(app)

    payment = await _create_unknown_payment(
        db_session, customer, electricity_service, provider, clock, audit_log, publisher
    )
    assert payment.state is PaymentStatus.UNKNOWN

    await _set_mode(app, {"mode": "down"})
    status = await adapter.query_payment(payment.reference)
    assert status.outcome is BillerOutcome.TIMEOUT

    applied = await _apply(
        db_session, payment, status, clock, audit_log, publisher
    )

    assert applied.state is PaymentStatus.UNKNOWN
    wallet = await get_by_user_id(db_session, customer.id)
    assert await available_balance(db_session, wallet.id) == Money("647.50")
