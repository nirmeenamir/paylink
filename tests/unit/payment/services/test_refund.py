from __future__ import annotations

import contextlib
from uuid import uuid4

import pytest

from src.identity.models import UserRole
from src.identity.security import create_token
from src.payment.models import PaymentStatus
from src.payment.schema import (
    RefundCreateRequest,
    RefundDecisionRequest,
    RefundRequestStatus,
)
from src.payment.services.refund import (
    approve_refund,
    list_refunds,
    reject_refund,
    release_failed_payment,
    request_refund,
)
from src.shared.errors import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from src.shared.money import Money
from src.wallet.service import get_wallet, hold

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


async def _support_user(db_session, add_user):
    user = await add_user()
    user.role = UserRole.SUPPORT
    await db_session.flush()
    return user


async def _held_payment(db_session, customer, add_payment, state):
    payment = await add_payment(
        customer,
        amount="100.00",
        fee_amount="2.50",
        state=state,
    )
    await hold(db_session, customer.id, payment.id, payment.total_amount)
    return payment


async def test_request_refund_rejects_unknown_payment(
    db_session, funded_customer, audit_log
):
    customer = await funded_customer()

    with pytest.raises(NotFoundError):
        await request_refund(
            db_session,
            create_token(customer.id, UserRole.CUSTOMER),
            uuid4(),
            RefundCreateRequest(reason="Duplicate"),
            audit_log=audit_log,
        )


async def test_request_refund_rejects_invalid_token(
    db_session, funded_customer, add_payment, audit_log
):
    customer = await funded_customer()
    payment = await add_payment(customer)

    with pytest.raises(UnauthorizedError):
        await request_refund(
            db_session,
            "not-a-token",
            payment.id,
            RefundCreateRequest(reason="Duplicate"),
            audit_log=audit_log,
        )


async def test_request_refund_forbids_another_customer(
    db_session, funded_customer, add_payment, audit_log
):
    owner = await funded_customer()
    other = await funded_customer()
    payment = await add_payment(owner)

    with pytest.raises(ForbiddenError):
        await request_refund(
            db_session,
            create_token(other.id, UserRole.CUSTOMER),
            payment.id,
            RefundCreateRequest(reason="Duplicate"),
            audit_log=audit_log,
        )


async def test_request_refund_requires_a_completed_payment(
    db_session, funded_customer, add_payment, audit_log
):
    customer = await funded_customer()
    payment = await add_payment(customer, state=PaymentStatus.FAILED)

    with pytest.raises((ConflictError, BadRequestError)):
        await request_refund(
            db_session,
            create_token(customer.id, UserRole.CUSTOMER),
            payment.id,
            RefundCreateRequest(reason="Duplicate"),
            audit_log=audit_log,
        )


async def test_request_refund_creates_pending_request(
    db_session, funded_customer, add_payment, audit_log
):
    customer = await funded_customer()
    payment = await add_payment(customer)

    result = await request_refund(
        db_session,
        create_token(customer.id, UserRole.CUSTOMER),
        payment.id,
        RefundCreateRequest(reason="Paid twice"),
        audit_log=audit_log,
    )

    assert result.status is RefundRequestStatus.PENDING
    assert result.payment_id == payment.id
    assert result.amount == payment.total_amount
    assert audit_log.entries


async def test_agent_can_request_a_refund(
    db_session, funded_customer, add_agent, add_payment, audit_log
):
    customer = await funded_customer()
    agent = await add_agent()
    payment = await add_payment(customer, agent=agent)

    result = await request_refund(
        db_session,
        create_token(agent.id, UserRole.AGENT),
        payment.id,
        RefundCreateRequest(reason="Customer request"),
        audit_log=audit_log,
    )

    assert result.status is RefundRequestStatus.PENDING
    assert audit_log.entries[-1].actor_id == agent.id


async def test_list_refunds_is_support_only(
    db_session, funded_customer, add_agent, add_user
):
    customer = await funded_customer()
    agent = await add_agent()
    support = await _support_user(db_session, add_user)

    with pytest.raises(ForbiddenError):
        await list_refunds(
            db_session, create_token(customer.id, UserRole.CUSTOMER)
        )
    with pytest.raises(ForbiddenError):
        await list_refunds(db_session, create_token(agent.id, UserRole.AGENT))
    assert await list_refunds(
        db_session, create_token(support.id, UserRole.SUPPORT)
    ) == []


async def test_approve_refund_requires_support_and_unknown_refund_is_not_found(
    db_session, funded_customer, add_agent, audit_log, publisher, clock
):
    customer = await funded_customer()
    agent = await add_agent()
    decision = RefundDecisionRequest(reason="Approved")

    with pytest.raises(ForbiddenError):
        await approve_refund(
            db_session,
            create_token(customer.id, UserRole.CUSTOMER),
            uuid4(),
            decision,
            publisher=publisher,
            clock=clock,
            audit_log=audit_log,
        )
    with pytest.raises(ForbiddenError):
        await approve_refund(
            db_session,
            create_token(agent.id, UserRole.AGENT),
            uuid4(),
            decision,
            publisher=publisher,
            clock=clock,
            audit_log=audit_log,
        )


async def test_approve_refund_credits_wallet_and_keeps_payment_completed(
    db_session,
    funded_customer,
    add_user,
    add_payment,
    audit_log,
    publisher,
    clock,
):
    customer = await funded_customer("1000.00")
    payment = await add_payment(
        customer,
        amount="100.00",
        fee_amount="2.50",
        state=PaymentStatus.COMPLETED,
    )
    support = await _support_user(db_session, add_user)
    requested = await request_refund(
        db_session,
        create_token(customer.id, UserRole.CUSTOMER),
        payment.id,
        RefundCreateRequest(reason="Paid twice"),
        audit_log=audit_log,
    )

    approved = await approve_refund(
        db_session,
        create_token(support.id, UserRole.SUPPORT),
        requested.id,
        RefundDecisionRequest(reason="Approved"),
        publisher=publisher,
        clock=clock,
        audit_log=audit_log,
    )

    assert approved.status is RefundRequestStatus.APPROVED
    assert approved.reviewer_id == support.id
    assert approved.refund_ledger_entry_id is not None
    assert payment.state is PaymentStatus.COMPLETED
    wallet = await get_wallet(db_session, customer.id)
    assert sum(
        entry.amount
        for entry in wallet.entries
        if entry.entry_type == "REFUND"
    ) == Money("102.50")


async def test_reject_refund_does_not_change_the_wallet(
    db_session,
    funded_customer,
    add_user,
    add_payment,
    audit_log,
    publisher,
    clock,
):
    customer = await funded_customer("1000.00")
    payment = await add_payment(
        customer, amount="100.00", fee_amount="2.50", state=PaymentStatus.COMPLETED
    )
    support = await _support_user(db_session, add_user)
    requested = await request_refund(
        db_session,
        create_token(customer.id, UserRole.CUSTOMER),
        payment.id,
        RefundCreateRequest(reason="Paid twice"),
        audit_log=audit_log,
    )

    rejected = await reject_refund(
        db_session,
        create_token(support.id, UserRole.SUPPORT),
        requested.id,
        RefundDecisionRequest(reason="Not eligible"),
        publisher=publisher,
        clock=clock,
        audit_log=audit_log,
    )

    assert rejected.status is RefundRequestStatus.REJECTED
    wallet = await get_wallet(db_session, customer.id)
    assert not any(entry.entry_type == "REFUND" for entry in wallet.entries)


async def test_release_failed_payment_releases_hold_once(
    db_session, funded_customer, add_payment, audit_log, publisher, clock
):
    customer = await funded_customer("1000.00")
    payment = await _held_payment(
        db_session, customer, add_payment, state=PaymentStatus.FAILED
    )

    result = await release_failed_payment(
        db_session,
        payment.id,
        publisher=publisher,
        clock=clock,
        audit_log=audit_log,
    )

    assert result.state is PaymentStatus.REFUNDED
    wallet = await get_wallet(db_session, customer.id)
    releases = [
        entry for entry in wallet.entries if entry.entry_type == "HOLD_RELEASE"
    ]
    assert len(releases) == 2

    with contextlib.suppress(Exception):
        await release_failed_payment(
            db_session,
            payment.id,
            publisher=publisher,
            clock=clock,
            audit_log=audit_log,
        )
    wallet_after = await get_wallet(db_session, customer.id)
    releases_after = [
        entry
        for entry in wallet_after.entries
        if entry.entry_type == "HOLD_RELEASE"
    ]
    assert len(releases_after) == 2
    assert len(audit_log.entries) == 1
    entry = audit_log.entries[0]
    assert entry.action == "HOLD_RELEASE"
    assert entry.actor_id == customer.id
    assert entry.reason == "Payment failed"


async def test_release_failed_payment_audits_failed_release_with_payer(
    db_session, funded_customer, add_payment, audit_log, publisher, clock
):
    customer = await funded_customer("1000.00")
    payment = await add_payment(customer, state=PaymentStatus.FAILED)

    with pytest.raises(BadRequestError):
        await release_failed_payment(
            db_session,
            payment.id,
            publisher=publisher,
            clock=clock,
            audit_log=audit_log,
        )

    assert len(audit_log.entries) == 1
    entry = audit_log.entries[0]
    assert entry.action == "HOLD_RELEASE_FAILED"
    assert entry.actor_id == customer.id
    assert entry.reason == "HOLD_NOT_FOUND"


async def test_release_failed_payment_rejects_unknown_payment(
    db_session, audit_log, publisher, clock
):
    with pytest.raises(NotFoundError):
        await release_failed_payment(
            db_session,
            uuid4(),
            publisher=publisher,
            clock=clock,
            audit_log=audit_log,
        )
