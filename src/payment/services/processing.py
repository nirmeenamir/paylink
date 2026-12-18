from __future__ import annotations

import logging
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.biller_catalog import get_biller_code
from src.core.clock import Clock, SystemClock
from src.fees import (
    CommissionService,
    FeeService,
    build_commission_service,
)
from src.identity import get_user_by_id
from src.identity.models import UserRole
from src.identity.security import decode_token
from src.payment.events import PaymentCompleted, PaymentFailed, PaymentUnknown
from src.payment.ports.biller import BillerOutcome, BillerResult
from src.payment.schema import (
    PaymentDetailResponse,
    PaymentLedgerEntryResponse,
    PaymentResponse,
    PaymentStatusHistoryResponse,
)
from src.shared.audit import AuditLogService
from src.shared.errors import ForbiddenError, NotFoundError, UnauthorizedError
from src.shared.events import EventPublisher
from src.shared.money import Money
from src.wallet import (
    charge,
    credit_commission,
    list_entries_for_payment,
    release,
)

from ..domain.payments import Payment as DomainPayment
from ..models import Payment, PaymentStatus, PaymentStatusHistory
from ..repository import (
    add_status_history,
    get_payment_by_id,
    get_payment_by_reference,
    get_payment_for_update,
    get_status_history,
    save_payment,
)

logger = logging.getLogger(__name__)


def _caller(token: str) -> tuple[UUID, UserRole]:
    try:
        payload = decode_token(token)
        return UUID(payload["sub"]), UserRole(payload["role"])
    except Exception as exc:
        raise UnauthorizedError("Invalid or expired token") from exc


def _clock(clock: Clock | None) -> Clock:
    return clock or SystemClock()


def _reason(reason: str) -> str:
    if len(reason) <= 255:
        return reason
    return f"{reason[:252]}..."


def _release_reason(reason: str | None) -> str:
    if reason is None or not reason.strip():
        return "Payment failed"
    return _reason(reason)


def _payer_id(payment: Payment) -> UUID:
    return payment.agent_id or payment.customer_id


def _response(payment: Payment) -> PaymentResponse:
    return PaymentResponse.model_validate(payment)


async def _transition(
    db: AsyncSession,
    payment: Payment,
    event: str,
    now: datetime,
    *,
    failure_reason: str | None = None,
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
    if failure_reason is not None:
        payment.failure_reason = _reason(failure_reason)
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
    db: AsyncSession,
    payment: Payment,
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


async def get_payment(
    db: AsyncSession,
    token: str,
    payment_id: UUID,
) -> PaymentResponse:
    caller_id, role = _caller(token)
    payment = await get_payment_by_id(db, payment_id)
    if payment is None:
        raise NotFoundError("Payment not found", code="PAYMENT_NOT_FOUND")

    if role is UserRole.CUSTOMER and payment.customer_id != caller_id:
        raise ForbiddenError("You cannot view this payment", code="PAYMENT_FORBIDDEN")
    if role is UserRole.AGENT and payment.agent_id != caller_id:
        raise ForbiddenError("You cannot view this payment", code="PAYMENT_FORBIDDEN")
    return _response(payment)


async def search_payment(
    db: AsyncSession,
    token: str,
    reference: str,
) -> PaymentDetailResponse:
    _, role = _caller(token)
    if role is not UserRole.SUPPORT:
        raise ForbiddenError("Support access required", code="SUPPORT_REQUIRED")
    payment = await get_payment_by_reference(db, reference)
    if payment is None:
        raise NotFoundError("Payment not found", code="PAYMENT_NOT_FOUND")

    history = await get_status_history(db, payment.id)
    entries = await list_entries_for_payment(db, payment.id)
    return PaymentDetailResponse(
        **_response(payment).model_dump(),
        status_history=[
            PaymentStatusHistoryResponse.model_validate(item) for item in history
        ],
        ledger_entries=[
            PaymentLedgerEntryResponse.model_validate(item) for item in entries
        ],
    )


async def apply_biller_result(
    db: AsyncSession,
    reference: str,
    result: BillerResult,
    *,
    publisher: EventPublisher,
    clock: Clock | None = None,
    fee_service: FeeService | None = None,
    audit_log: AuditLogService | None = None,
    commission_service: CommissionService | None = None,
) -> PaymentResponse:
    found = await get_payment_by_reference(db, reference)
    if found is None:
        raise NotFoundError("Payment not found", code="PAYMENT_NOT_FOUND")
    payment = await get_payment_for_update(db, found.id)
    if payment is None:
        raise NotFoundError("Payment not found", code="PAYMENT_NOT_FOUND")

    now = _clock(clock).now()
    audit = audit_log or AuditLogService(db)
    state = payment.state

    if result.outcome is BillerOutcome.CONFIRMED:
        if state is PaymentStatus.SENT_TO_BILLER:
            event_name = "on_biller_confirmed"
        elif state is PaymentStatus.UNKNOWN:
            event_name = "on_late_confirmation"
        else:
            logger.warning(
                "Ignoring duplicate confirmation for payment %s in state %s",
                payment.reference,
                state.value,
            )
            return _response(payment)

        payment.biller_transaction_id = result.biller_transaction_id
        await _transition(db, payment, event_name, now)
        await charge(
            db,
            payment.customer_id,
            payment.id,
            payment.total_amount,
            payment.amount,
            payment.fee_amount,
        )
        await audit.record(
            action="CHARGE",
            entity_type="Payment",
            entity_id=payment.id,
            actor_id=_payer_id(payment),
            reason="Biller confirmed payment",
        )
        await audit.record(
            action="FEE_INCOME",
            entity_type="Payment",
            entity_id=payment.id,
            actor_id=_payer_id(payment),
            reason="Fee earned on completed payment",
        )
        if payment.agent_id is not None:
            commissions = commission_service or build_commission_service(db)
            commission = await commissions.record(
                payment_id=payment.id,
                agent_id=payment.agent_id,
                fee=payment.fee_amount,
            )
            if commission.amount > Money.zero():
                await credit_commission(
                    db, payment.agent_id, payment.id, commission.amount
                )
                await audit.record(
                    action="COMMISSION",
                    entity_type="Payment",
                    entity_id=payment.id,
                    actor_id=_payer_id(payment),
                    reason="Agent commission earned",
                )
        await audit.record(
            action="PAYMENT_COMPLETED",
            entity_type="Payment",
            entity_id=payment.id,
            actor_id=_payer_id(payment),
            reason="Payment completed",
        )
        fields = await _event_fields(db, payment)
        event = PaymentCompleted(**fields, total=payment.total_amount)
        await db.commit()
        await publisher.publish(event)
        return _response(payment)

    if result.outcome in (BillerOutcome.REFUSED, BillerOutcome.NOT_FOUND):
        if state is PaymentStatus.SENT_TO_BILLER:
            event_name = "on_biller_refused"
        elif state is PaymentStatus.UNKNOWN:
            event_name = "on_late_refusal"
        else:
            logger.warning(
                "Ignoring duplicate refusal for payment %s in state %s",
                payment.reference,
                state.value,
            )
            return _response(payment)

        failure_reason = (
            f"BILLER_REFUSED: {result.error_code or result.outcome.value}"
        )
        await _transition(
            db, payment, event_name, now, failure_reason=failure_reason
        )
        await release(
            db, payment.customer_id, payment.id, payment.total_amount
        )
        await audit.record(
            action="HOLD_RELEASE",
            entity_type="Payment",
            entity_id=payment.id,
            actor_id=_payer_id(payment),
            reason=_release_reason(payment.failure_reason or failure_reason),
        )
        await _transition(db, payment, "on_hold_released", now)
        await audit.record(
            action="PAYMENT_FAILED",
            entity_type="Payment",
            entity_id=payment.id,
            actor_id=_payer_id(payment),
            reason=_reason(failure_reason),
        )
        fields = await _event_fields(db, payment)
        event = PaymentFailed(
            **fields,
            total=payment.total_amount,
            failure_reason=payment.failure_reason or failure_reason,
        )
        await db.commit()
        await publisher.publish(event)
        return _response(payment)

    if result.outcome is BillerOutcome.TIMEOUT:
        if state is not PaymentStatus.SENT_TO_BILLER:
            logger.warning(
                "Ignoring timeout for payment %s in state %s",
                payment.reference,
                state.value,
            )
            return _response(payment)
        await _transition(db, payment, "on_timeout", now)
        await audit.record(
            action="PAYMENT_UNKNOWN",
            entity_type="Payment",
            entity_id=payment.id,
            actor_id=_payer_id(payment),
            reason="Biller response timed out",
        )
        fields = await _event_fields(db, payment)
        event = PaymentUnknown(**fields, total=payment.total_amount)
        await db.commit()
        await publisher.publish(event)
        return _response(payment)

    if result.outcome is BillerOutcome.PENDING:
        return _response(payment)

    logger.warning(
        "Unhandled biller outcome %s for payment %s",
        result.outcome,
        payment.reference,
    )
    return _response(payment)


__all__ = ["apply_biller_result", "get_payment", "search_payment"]
