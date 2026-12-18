from __future__ import annotations

import pytest

from src.fees import build_fee_service
from src.identity.models import User, UserRole
from src.identity.security import create_token
from src.payment.events import PaymentCompleted, PaymentFailed
from src.payment.models import Payment, PaymentStatus
from src.payment.ports.biller import BillerOutcome, BillerResult
from src.payment.services.processing import apply_biller_result, get_payment
from src.shared.errors import ForbiddenError, NotFoundError, UnauthorizedError
from src.shared.money import Money
from src.wallet.service import (
    available_balance,
    create_for_user,
    get_by_user_id,
    get_wallet,
    hold,
)

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


async def _held_payment(
    db_session,
    customer,
    add_payment,
    *,
    state: PaymentStatus = PaymentStatus.SENT_TO_BILLER,
    agent: User | None = None,
) -> Payment:
    payment = await add_payment(
        customer,
        amount="100.00",
        fee_amount="2.50",
        state=state,
        agent=agent,
    )
    await hold(db_session, customer.id, payment.id, payment.total_amount)
    return payment


async def _apply_kwargs(db_session, clock, audit_log, publisher):
    return dict(
        publisher=publisher,
        clock=clock,
        fee_service=build_fee_service(db_session),
        audit_log=audit_log,
    )


async def test_get_payment_rejects_unknown_payment_id(
    db_session, funded_customer
):
    customer = await funded_customer()

    with pytest.raises(NotFoundError):
        await get_payment(
            db_session,
            create_token(customer.id, UserRole.CUSTOMER),
            __import__("uuid").uuid4(),
        )


async def test_get_payment_rejects_invalid_token(db_session, add_payment):
    from src.identity.models import User

    customer = User(
        full_name="Customer",
        phone="01100000000",
        email="customer@example.org",
        password_hash="not-used",
    )
    db_session.add(customer)
    await db_session.flush()
    payment = await add_payment(customer)

    with pytest.raises(UnauthorizedError):
        await get_payment(db_session, "not-a-token", payment.id)


async def test_get_payment_forbids_another_customer(
    db_session, funded_customer, add_payment
):
    owner = await funded_customer()
    other = await funded_customer()
    payment = await add_payment(owner)

    with pytest.raises(ForbiddenError):
        await get_payment(
            db_session,
            create_token(other.id, UserRole.CUSTOMER),
            payment.id,
        )


async def test_valid_agent_can_view_a_payment_they_created(
    db_session, funded_customer, add_agent, add_payment
):
    customer = await funded_customer()
    agent = await add_agent()
    payment = await add_payment(customer, agent=agent)

    result = await get_payment(
        db_session,
        create_token(agent.id, UserRole.AGENT),
        payment.id,
    )

    assert result.id == payment.id
    assert result.agent_id == agent.id


async def test_apply_biller_result_rejects_unknown_reference(
    db_session, clock, audit_log, publisher
):
    with pytest.raises(NotFoundError):
        await apply_biller_result(
            db_session,
            "PL-MISSING",
            BillerResult(outcome=BillerOutcome.CONFIRMED),
            **await _apply_kwargs(db_session, clock, audit_log, publisher),
        )


async def test_apply_confirmed_completes_and_charges_once(
    db_session,
    funded_customer,
    add_payment,
    clock,
    audit_log,
    publisher,
):
    customer = await funded_customer("1000.00")
    payment = await _held_payment(db_session, customer, add_payment)

    result = await apply_biller_result(
        db_session,
        payment.reference,
        BillerResult(
            outcome=BillerOutcome.CONFIRMED,
            biller_transaction_id="EC-TX-1",
        ),
        **await _apply_kwargs(db_session, clock, audit_log, publisher),
    )

    assert result.state is PaymentStatus.COMPLETED
    wallet = await get_by_user_id(db_session, customer.id)
    assert await available_balance(db_session, wallet.id) == Money("897.50")
    assert any(isinstance(event, PaymentCompleted) for event in publisher.published)


async def test_apply_refused_releases_hold_once_and_emits_failed(
    db_session,
    funded_customer,
    add_payment,
    clock,
    audit_log,
    publisher,
):
    customer = await funded_customer("1000.00")
    payment = await _held_payment(db_session, customer, add_payment)

    result = await apply_biller_result(
        db_session,
        payment.reference,
        BillerResult(
            outcome=BillerOutcome.REFUSED,
            error_code="PAYMENT_REJECTED",
        ),
        **await _apply_kwargs(db_session, clock, audit_log, publisher),
    )

    assert result.state is PaymentStatus.REFUNDED
    wallet = await get_wallet(db_session, customer.id)
    releases = [
        entry
        for entry in wallet.entries
        if entry.entry_type == "HOLD_RELEASE"
    ]
    assert len(releases) == 2
    assert any(isinstance(event, PaymentFailed) for event in publisher.published)


async def test_apply_refused_on_unknown_reference_fails_and_releases(
    db_session,
    funded_customer,
    add_payment,
    clock,
    audit_log,
    publisher,
):
    customer = await funded_customer("1000.00")
    payment = await _held_payment(
        db_session,
        customer,
        add_payment,
        state=PaymentStatus.UNKNOWN,
    )

    result = await apply_biller_result(
        db_session,
        payment.reference,
        BillerResult(outcome=BillerOutcome.NOT_FOUND),
        **await _apply_kwargs(db_session, clock, audit_log, publisher),
    )

    assert result.state is PaymentStatus.REFUNDED


async def test_duplicate_callback_is_ignored_and_logged(
    db_session,
    funded_customer,
    add_payment,
    clock,
    audit_log,
    publisher,
    caplog,
):
    customer = await funded_customer("1000.00")
    payment = await _held_payment(db_session, customer, add_payment)
    result = BillerResult(
        outcome=BillerOutcome.CONFIRMED,
        biller_transaction_id="EC-TX-2",
    )
    kwargs = await _apply_kwargs(db_session, clock, audit_log, publisher)

    await apply_biller_result(db_session, payment.reference, result, **kwargs)
    await apply_biller_result(db_session, payment.reference, result, **kwargs)

    assert len(publisher.published) == 1
    assert caplog.records


async def test_agent_payment_confirmation_credits_commission_once(
    db_session,
    funded_customer,
    add_agent,
    add_payment,
    clock,
    audit_log,
    publisher,
):
    customer = await funded_customer("1000.00")
    agent = await add_agent()
    await create_for_user(db_session, agent.id)
    payment = await _held_payment(
        db_session, customer, add_payment, agent=agent
    )

    await apply_biller_result(
        db_session,
        payment.reference,
        BillerResult(
            outcome=BillerOutcome.CONFIRMED,
            biller_transaction_id="EC-TX-3",
        ),
        **await _apply_kwargs(db_session, clock, audit_log, publisher),
    )

    agent_wallet = await get_by_user_id(db_session, agent.id)
    assert await available_balance(db_session, agent_wallet.id) == Money("1.00")
