from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.biller_catalog import get_biller_code
from src.core.clock import Clock, SystemClock
from src.identity import get_user_by_id
from src.identity.models import UserRole
from src.identity.security import decode_token
from src.payment.events import PaymentFailed, PaymentRefunded
from src.payment.schema import (
    PaymentResponse,
    RefundCreateRequest,
    RefundDecisionRequest,
    RefundRequestResponse,
    RefundRequestStatus,
)
from src.shared.audit import AuditLogService
from src.shared.errors import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from src.shared.events import EventPublisher
from src.wallet import credit_refund, release

from ..domain.payments import Payment as DomainPayment
from ..models import (
    Payment,
    PaymentStatus,
    PaymentStatusHistory,
    RefundRequestModel,
)
from ..repository import (
    add_status_history,
    create_refund_request,
    get_blocking_refund_request_for_payment,
    get_payment_by_id,
    get_payment_for_update,
    get_refund_request_for_update,
    list_refund_requests,
    save_payment,
    save_refund_request,
)


def _caller(token: str) -> tuple[UUID, UserRole]:
    try:
        payload = decode_token(token)
        return UUID(payload["sub"]), UserRole(payload["role"])
    except Exception as exc:
        raise UnauthorizedError("Invalid or expired token") from exc


def _clock(clock: Clock | None) -> Clock:
    return clock or SystemClock()


def _reason(reason: str | None) -> str | None:
    if reason is None:
        return None
    if len(reason) <= 255:
        return reason
    return f"{reason[:252]}..."


def _release_reason(reason: str | None) -> str:
    if reason is None or not reason.strip():
        reason = "Payment failed"
    if len(reason) <= 255:
        return reason
    return f"{reason[:252]}..."


def _payer_id(payment: Payment) -> UUID:
    return payment.agent_id or payment.customer_id


def _response(payment: Payment) -> PaymentResponse:
    return PaymentResponse.model_validate(payment)


def _refund_response(
    refund: RefundRequestModel, payment: Payment
) -> RefundRequestResponse:
    return RefundRequestResponse(
        id=refund.id,
        payment_id=refund.payment_id,
        payment_reference=payment.reference,
        customer_id=refund.customer_id,
        amount=refund.amount,
        reason=refund.reason,
        status=refund.status,
        requested_at=refund.requested_at,
        reviewed_at=refund.reviewed_at,
        reviewer_id=refund.reviewer_id,
        decision_reason=refund.decision_reason,
        refund_ledger_entry_id=refund.refund_ledger_entry_id,
    )


async def _transition(
    db: AsyncSession,
    payment: Payment,
    event: str,
    now: datetime,
) -> None:
    previous = payment.state
    domain_payment = DomainPayment(
        id=payment.id,
        reference=payment.reference,
        idempotency_key=payment.idempotency_key,
        customer_id=payment.customer_id,
        agent_id=payment.agent_id,
        service_id=payment.service_id,
        bill_reference=payment.bill_reference,
        amount=payment.amount,
        fee_amount=payment.fee_amount,
        total_amount=payment.total_amount,
        state=payment.state,
        biller_transaction_id=payment.biller_transaction_id,
        failure_reason=payment.failure_reason,
        created_at=payment.created_at,
        updated_at=payment.updated_at,
    )
    domain_payment.transition(event)
    payment.state = domain_payment.state
    payment.updated_at = now
    await save_payment(db, payment)
    await add_status_history(
        db,
        PaymentStatusHistory(
            payment_id=payment.id,
            from_state=previous,
            to_state=payment.state,
            event=event,
            created_at=now,
        ),
    )


async def _event_fields(
    db: AsyncSession, payment: Payment
) -> dict[str, object]:
    customer = await get_user_by_id(db, payment.customer_id)
    biller_code = await get_biller_code(db, payment.service_id)
    return {
        "payment_id": payment.id,
        "reference": payment.reference,
        "customer_id": payment.customer_id,
        "customer_phone": customer.phone,
        "customer_email": str(customer.email) if customer.email else None,
        "biller_code": biller_code,
        "amount": payment.amount,
        "fee_amount": payment.fee_amount,
    }


async def request_refund(
    db: AsyncSession,
    token: str,
    payment_id: UUID,
    data: RefundCreateRequest,
    *,
    audit_log: AuditLogService | None = None,
    clock: Clock | None = None,
) -> RefundRequestResponse:
    caller_id, role = _caller(token)
    payment = await get_payment_for_update(db, payment_id)
    if payment is None:
        raise NotFoundError("Payment not found", code="PAYMENT_NOT_FOUND")

    is_owner = role is UserRole.CUSTOMER and payment.customer_id == caller_id
    is_agent = role is UserRole.AGENT and payment.agent_id == caller_id
    if not (is_owner or is_agent):
        raise ForbiddenError(
            "You cannot request a refund for this payment",
            code="PAYMENT_FORBIDDEN",
        )
    if payment.state is not PaymentStatus.COMPLETED:
        raise ConflictError(
            "Only completed payments can be refunded",
            code="PAYMENT_NOT_REFUNDABLE",
        )
    existing = await get_blocking_refund_request_for_payment(db, payment.id)
    if existing is not None:
        raise ConflictError(
            "A refund request already exists for this payment",
            code="REFUND_ALREADY_REQUESTED",
        )

    now = _clock(clock).now()
    refund = await create_refund_request(
        db,
        RefundRequestModel(
            payment_id=payment.id,
            customer_id=payment.customer_id,
            amount=payment.total_amount,
            reason=data.reason,
            status=RefundRequestStatus.PENDING,
            requested_at=now,
        ),
    )
    audit = audit_log or AuditLogService(db)
    await audit.record(
        action="REFUND_REQUESTED",
        entity_type="RefundRequest",
        entity_id=refund.id,
        actor_id=caller_id,
        reason=_reason(data.reason or "Refund requested"),
    )
    await save_refund_request(db, refund)
    await db.commit()
    return _refund_response(refund, payment)


async def list_refunds(
    db: AsyncSession,
    token: str,
    status: RefundRequestStatus | None = None,
) -> list[RefundRequestResponse]:
    _, role = _caller(token)
    if role is not UserRole.SUPPORT:
        raise ForbiddenError("Support access required", code="SUPPORT_REQUIRED")

    refunds = await list_refund_requests(db, status)
    responses: list[RefundRequestResponse] = []
    for refund in refunds:
        payment = await get_payment_by_id(db, refund.payment_id)
        if payment is None:
            continue
        responses.append(_refund_response(refund, payment))
    return responses


async def approve_refund(
    db: AsyncSession,
    token: str,
    refund_id: UUID,
    data: RefundDecisionRequest,
    *,
    publisher: EventPublisher,
    clock: Clock | None = None,
    audit_log: AuditLogService | None = None,
) -> RefundRequestResponse:
    caller_id, role = _caller(token)
    if role is not UserRole.SUPPORT:
        raise ForbiddenError("Support access required", code="SUPPORT_REQUIRED")

    refund = await get_refund_request_for_update(db, refund_id)
    if refund is None:
        raise NotFoundError("Refund request not found", code="REFUND_NOT_FOUND")
    if refund.status is not RefundRequestStatus.PENDING:
        raise ConflictError(
            "Refund request has already been reviewed",
            code="REFUND_ALREADY_REVIEWED",
        )
    payment = await get_payment_for_update(db, refund.payment_id)
    if payment is None:
        raise NotFoundError("Payment not found", code="PAYMENT_NOT_FOUND")
    if payment.state is not PaymentStatus.COMPLETED:
        raise ConflictError(
            "Only completed payments can be refunded",
            code="PAYMENT_NOT_REFUNDABLE",
        )

    entry = await credit_refund(db, payment.customer_id, payment.id, refund.amount)
    now = _clock(clock).now()
    refund.status = RefundRequestStatus.APPROVED
    refund.reviewer_id = caller_id
    refund.reviewed_at = now
    refund.decision_reason = data.reason
    refund.refund_ledger_entry_id = entry.id
    await save_refund_request(db, refund)

    audit = audit_log or AuditLogService(db)
    await audit.record(
        action="REFUND_APPROVED",
        entity_type="RefundRequest",
        entity_id=refund.id,
        actor_id=caller_id,
        reason=_reason(data.reason or "Refund approved"),
    )
    fields = await _event_fields(db, payment)
    await db.commit()
    await publisher.publish(PaymentRefunded(**fields, total=refund.amount))
    return _refund_response(refund, payment)


async def reject_refund(
    db: AsyncSession,
    token: str,
    refund_id: UUID,
    data: RefundDecisionRequest,
    *,
    publisher: EventPublisher,
    clock: Clock | None = None,
    audit_log: AuditLogService | None = None,
) -> RefundRequestResponse:
    del publisher
    caller_id, role = _caller(token)
    if role is not UserRole.SUPPORT:
        raise ForbiddenError("Support access required", code="SUPPORT_REQUIRED")

    refund = await get_refund_request_for_update(db, refund_id)
    if refund is None:
        raise NotFoundError("Refund request not found", code="REFUND_NOT_FOUND")
    if refund.status is not RefundRequestStatus.PENDING:
        raise ConflictError(
            "Refund request has already been reviewed",
            code="REFUND_ALREADY_REVIEWED",
        )
    payment = await get_payment_by_id(db, refund.payment_id)
    if payment is None:
        raise NotFoundError("Payment not found", code="PAYMENT_NOT_FOUND")

    now = _clock(clock).now()
    refund.status = RefundRequestStatus.REJECTED
    refund.reviewer_id = caller_id
    refund.reviewed_at = now
    refund.decision_reason = data.reason
    await save_refund_request(db, refund)

    audit = audit_log or AuditLogService(db)
    await audit.record(
        action="REFUND_REJECTED",
        entity_type="RefundRequest",
        entity_id=refund.id,
        actor_id=caller_id,
        reason=_reason(data.reason or "Refund rejected"),
    )
    await db.commit()
    return _refund_response(refund, payment)


async def release_failed_payment(
    db: AsyncSession,
    payment_id: UUID,
    *,
    publisher: EventPublisher,
    clock: Clock | None = None,
    audit_log: AuditLogService | None = None,
) -> PaymentResponse:
    payment = await get_payment_for_update(db, payment_id)
    if payment is None:
        raise NotFoundError("Payment not found", code="PAYMENT_NOT_FOUND")
    if payment.state is PaymentStatus.REFUNDED:
        return _response(payment)
    if payment.state is not PaymentStatus.FAILED:
        raise ConflictError(
            "Only failed payments can release their held funds",
            code="PAYMENT_NOT_FAILED",
        )

    now = _clock(clock).now()
    audit = audit_log or AuditLogService(db)
    try:
        await release(db, payment.customer_id, payment.id, payment.total_amount)
    except BadRequestError as exc:
        if exc.code == "HOLD_NOT_FOUND":
            await audit.record(
                action="HOLD_RELEASE_FAILED",
                entity_type="Payment",
                entity_id=payment.id,
                actor_id=_payer_id(payment),
                reason="HOLD_NOT_FOUND",
            )
            await db.commit()
        raise

    await _transition(db, payment, "on_hold_released", now)
    await audit.record(
        action="HOLD_RELEASE",
        entity_type="Payment",
        entity_id=payment.id,
        actor_id=_payer_id(payment),
        reason=_release_reason(payment.failure_reason),
    )
    fields = await _event_fields(db, payment)
    await db.commit()
    failure_reason = payment.failure_reason or "PAYMENT_FAILED"
    await publisher.publish(
        PaymentFailed(
            **fields,
            total=payment.total_amount,
            failure_reason=failure_reason,
        )
    )
    return _response(payment)


__all__ = [
    "approve_refund",
    "list_refunds",
    "reject_refund",
    "release_failed_payment",
    "request_refund",
]
