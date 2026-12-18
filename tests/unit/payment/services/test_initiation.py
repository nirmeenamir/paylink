from __future__ import annotations

import pytest

from src.biller_catalog.models import BillerServiceModel
from src.fees import FeeService, build_commission_service, build_fee_service
from src.fraud.domain.models import FraudResult
from src.identity.models import UserRole
from src.identity.security import create_token
from src.payment.events import PaymentCompleted
from src.payment.models import PaymentStatus
from src.payment.ports.biller import (
    BillerOutcome,
    BillerResult,
)
from src.payment.schema import (
    AgentPaymentCreateRequest,
    PaymentCreateRequest,
)
from src.payment.services.initiation import (
    create_agent_payment,
    create_payment,
    inquire_bill,
)
from src.shared.errors import (
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from src.shared.money import Money
from src.wallet.service import (
    available_balance,
    create_for_user,
    get_by_user_id,
)
from tests.fakes.payment import ScriptedFraudChain

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


def _payment_request(service: BillerServiceModel, **overrides) -> PaymentCreateRequest:
    data = {
        "idempotency_key": "idem-1",
        "service_id": service.id,
        "bill_reference": "BILL-0001",
        "fields": {"meter_number": "10000001"},
        "amount": Money("350.00"),
    }
    data.update(overrides)
    return PaymentCreateRequest(**data)


def _agent_request(
    service: BillerServiceModel, customer_id, **overrides
) -> AgentPaymentCreateRequest:
    data = _payment_request(service, **overrides).model_dump()
    data["customer_id"] = customer_id
    return AgentPaymentCreateRequest(**data)


async def _fee_service(db_session) -> FeeService:
    return build_fee_service(db_session)


def _assert_audit_reasons(entries, actor_id):
    assert entries
    for entry in entries:
        assert entry.actor_id == actor_id
        assert entry.reason is not None and entry.reason.strip()
        assert len(entry.reason) <= 255


async def test_inquire_bill_rejects_unknown_biller(
    db_session, funded_customer, electricity_service, clock, biller_provider
):
    customer = await funded_customer()

    with pytest.raises(NotFoundError):
        await inquire_bill(
            db_session,
            create_token(customer.id, UserRole.CUSTOMER),
            "UNKNOWN",
            electricity_service.id,
            {"meter_number": "10000001"},
            biller_provider=biller_provider,
            clock=clock,
        )


async def test_inquire_bill_rejects_invalid_token(
    db_session, funded_customer, electricity_service, clock, biller_provider
):
    await funded_customer()

    with pytest.raises(UnauthorizedError):
        await inquire_bill(
            db_session,
            "not-a-token",
            "ELECTROCO",
            electricity_service.id,
            {"meter_number": "10000001"},
            biller_provider=biller_provider,
            clock=clock,
        )


async def test_inquire_bill_returns_bill_fee_and_total(
    db_session, funded_customer, electricity_service, clock, biller_provider
):
    customer = await funded_customer()
    fee_service = await _fee_service(db_session)

    result = await inquire_bill(
        db_session,
        create_token(customer.id, UserRole.CUSTOMER),
        "ELECTROCO",
        electricity_service.id,
        {"meter_number": "10000001"},
        biller_provider=biller_provider,
        clock=clock,
        fee_service=fee_service,
    )

    assert result.biller_code == "ELECTROCO"
    assert result.bill_amount == Money("350.00")
    assert result.fee_amount == Money("2.50")
    assert result.total_amount == Money("352.50")


async def test_create_payment_rejects_invalid_token(
    db_session,
    funded_customer,
    electricity_service,
    clock,
    biller_provider,
    audit_log,
    publisher,
):
    await funded_customer()

    with pytest.raises(UnauthorizedError):
        await create_payment(
            db_session,
            "not-a-token",
            _payment_request(electricity_service),
            biller_provider=biller_provider,
            publisher=publisher,
            clock=clock,
            fee_service=await _fee_service(db_session),
            fraud_chain=ScriptedFraudChain(),
            audit_log=audit_log,
        )


async def test_create_payment_completes_and_charges_the_customer(
    db_session,
    funded_customer,
    electricity_service,
    clock,
    biller_provider,
    biller_adapter,
    audit_log,
    publisher,
):
    customer = await funded_customer("1000.00")

    payment = await create_payment(
        db_session,
        create_token(customer.id, UserRole.CUSTOMER),
        _payment_request(electricity_service),
        biller_provider=biller_provider,
        publisher=publisher,
        clock=clock,
        fee_service=await _fee_service(db_session),
        fraud_chain=ScriptedFraudChain(),
        audit_log=audit_log,
    )

    assert payment.state is PaymentStatus.COMPLETED
    wallet = await get_by_user_id(db_session, customer.id)
    assert await available_balance(db_session, wallet.id) == Money("647.50")
    assert len(biller_adapter.calls) == 1
    assert any(isinstance(event, PaymentCompleted) for event in publisher.published)
    assert {entry.action for entry in audit_log.entries} == {
        "HOLD",
        "CHARGE",
        "FEE_INCOME",
        "PAYMENT_COMPLETED",
    }
    _assert_audit_reasons(audit_log.entries, customer.id)


async def test_create_payment_rejects_on_fraud_failure(
    db_session,
    funded_customer,
    electricity_service,
    clock,
    biller_provider,
    biller_adapter,
    audit_log,
    publisher,
):
    customer = await funded_customer("1000.00")
    fraud = ScriptedFraudChain(
        result=FraudResult.rejected("VELOCITY", "Too many payments")
    )

    payment = await create_payment(
        db_session,
        create_token(customer.id, UserRole.CUSTOMER),
        _payment_request(electricity_service),
        biller_provider=biller_provider,
        publisher=publisher,
        clock=clock,
        fee_service=await _fee_service(db_session),
        fraud_chain=fraud,
        audit_log=audit_log,
    )

    assert payment.state is PaymentStatus.REJECTED
    assert biller_adapter.calls == []
    assert publisher.published == []


async def test_create_payment_rejects_insufficient_funds(
    db_session,
    funded_customer,
    electricity_service,
    clock,
    biller_provider,
    biller_adapter,
    audit_log,
    publisher,
):
    customer = await funded_customer("10.00")

    payment = await create_payment(
        db_session,
        create_token(customer.id, UserRole.CUSTOMER),
        _payment_request(electricity_service),
        biller_provider=biller_provider,
        publisher=publisher,
        clock=clock,
        fee_service=await _fee_service(db_session),
        fraud_chain=ScriptedFraudChain(),
        audit_log=audit_log,
    )

    assert payment.state is PaymentStatus.REJECTED
    assert biller_adapter.calls == []


async def test_create_payment_timeout_marks_unknown_and_keeps_hold(
    db_session,
    funded_customer,
    electricity_service,
    clock,
    biller_provider,
    biller_adapter,
    audit_log,
    publisher,
):
    customer = await funded_customer("1000.00")
    biller_adapter._payment_results = [BillerResult(outcome=BillerOutcome.TIMEOUT)]

    payment = await create_payment(
        db_session,
        create_token(customer.id, UserRole.CUSTOMER),
        _payment_request(electricity_service),
        biller_provider=biller_provider,
        publisher=publisher,
        clock=clock,
        fee_service=await _fee_service(db_session),
        fraud_chain=ScriptedFraudChain(),
        audit_log=audit_log,
    )

    assert payment.state is PaymentStatus.UNKNOWN
    wallet = await get_by_user_id(db_session, customer.id)
    assert await available_balance(db_session, wallet.id) == Money("647.50")
    assert await available_balance(db_session, wallet.id) > Money("0")
    assert {entry.action for entry in audit_log.entries} == {
        "HOLD",
        "PAYMENT_UNKNOWN",
    }
    _assert_audit_reasons(audit_log.entries, customer.id)


async def test_create_payment_idempotent_replay_returns_the_first_payment(
    db_session,
    funded_customer,
    electricity_service,
    clock,
    biller_provider,
    biller_adapter,
    audit_log,
    publisher,
):
    customer = await funded_customer("1000.00")
    data = _payment_request(electricity_service)
    kwargs = dict(
        biller_provider=biller_provider,
        publisher=publisher,
        clock=clock,
        fee_service=await _fee_service(db_session),
        fraud_chain=ScriptedFraudChain(),
        audit_log=audit_log,
    )

    first = await create_payment(
        db_session, create_token(customer.id, UserRole.CUSTOMER), data, **kwargs
    )
    second = await create_payment(
        db_session, create_token(customer.id, UserRole.CUSTOMER), data, **kwargs
    )

    assert second.id == first.id
    assert len(biller_adapter.calls) == 1


async def test_create_agent_payment_requires_an_agent(
    db_session,
    funded_customer,
    electricity_service,
    clock,
    biller_provider,
    audit_log,
    publisher,
):
    customer = await funded_customer()
    agent = await add_agent(db_session)
    customer_token = create_token(customer.id, UserRole.CUSTOMER)

    with pytest.raises(ForbiddenError):
        await create_agent_payment(
            db_session,
            customer_token,
            _agent_request(electricity_service, customer.id),
            biller_provider=biller_provider,
            publisher=publisher,
            clock=clock,
            fee_service=await _fee_service(db_session),
            fraud_chain=ScriptedFraudChain(),
            audit_log=audit_log,
        )
    assert agent.id is not None


async def add_agent(db_session):
    from src.identity.models import User

    agent = User(
        full_name="Agent Ali",
        phone="01200000001",
        email="agent@example.org",
        password_hash="not-used",
        role=UserRole.AGENT,
    )
    db_session.add(agent)
    await db_session.flush()
    return agent


async def test_create_agent_payment_credits_commission_to_the_agent(
    db_session,
    funded_customer,
    electricity_service,
    clock,
    biller_provider,
    audit_log,
    publisher,
):
    customer = await funded_customer("1000.00")
    agent = await add_agent(db_session)
    await create_for_user(db_session, agent.id)

    payment = await create_agent_payment(
        db_session,
        create_token(agent.id, UserRole.AGENT),
        _agent_request(electricity_service, customer.id),
        biller_provider=biller_provider,
        publisher=publisher,
        clock=clock,
        fee_service=await _fee_service(db_session),
        fraud_chain=ScriptedFraudChain(),
        audit_log=audit_log,
    )

    assert payment.agent_id == agent.id
    assert payment.customer_id == customer.id
    agent_wallet = await get_by_user_id(db_session, agent.id)
    assert await available_balance(db_session, agent_wallet.id) == Money("1.00")
    commissions = build_commission_service(db_session)
    assert await commissions.total_for_payments([payment.id]) == Money("1.00")
    assert {entry.action for entry in audit_log.entries} == {
        "HOLD",
        "CHARGE",
        "FEE_INCOME",
        "COMMISSION",
        "PAYMENT_COMPLETED",
    }
    _assert_audit_reasons(audit_log.entries, agent.id)


async def test_create_payment_biller_refusal_audits_release_and_failure(
    db_session,
    funded_customer,
    electricity_service,
    clock,
    biller_provider,
    biller_adapter,
    audit_log,
    publisher,
):
    customer = await funded_customer("1000.00")
    biller_adapter._payment_results = [
        BillerResult(outcome=BillerOutcome.REFUSED, error_code="PAYMENT_REJECTED")
    ]

    payment = await create_payment(
        db_session,
        create_token(customer.id, UserRole.CUSTOMER),
        _payment_request(electricity_service),
        biller_provider=biller_provider,
        publisher=publisher,
        clock=clock,
        fee_service=await _fee_service(db_session),
        fraud_chain=ScriptedFraudChain(),
        audit_log=audit_log,
    )

    assert payment.state is PaymentStatus.REFUNDED
    assert {entry.action for entry in audit_log.entries} == {
        "HOLD",
        "HOLD_RELEASE",
        "PAYMENT_FAILED",
    }
    _assert_audit_reasons(audit_log.entries, customer.id)
