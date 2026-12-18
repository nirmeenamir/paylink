from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from src.biller_catalog import check_payment_input, get_payable_service
from src.core.clock import Clock, SystemClock
from src.fees import (
    CommissionService,
    FeeService,
    build_commission_service,
    build_fee_service,
)
from src.fraud import FraudChain, FraudRequest, build_fraud_chain
from src.identity import get_user_by_id
from src.identity.models import UserRole
from src.identity.security import decode_token
from src.payment.events import PaymentCompleted, PaymentFailed, PaymentUnknown
from src.payment.ports.biller import (
    BillerAdapterProvider,
    BillerNotSupportedError,
    BillerOutcome,
    BillerPaymentRequest,
    BillerResult,
)
from src.payment.schema import (
    AgentPaymentCreateRequest,
    BillInquiryResponse,
    PaymentCreateRequest,
    PaymentResponse,
)
from src.shared.audit import AuditLogService
from src.shared.errors import (
    BadRequestError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from src.shared.events import EventPublisher
from src.shared.money import Money
from src.wallet import charge, credit_commission, hold, release

from ..domain.payments import Payment as DomainPayment
from ..models import IdempotencyRecord, Payment, PaymentStatus, PaymentStatusHistory
from ..repository import (
    add_status_history,
    create_idempotency_record,
    get_idempotency_record_by_key,
    get_payment_by_id,
    save_payment,
    update_idempotency_record,
)
from ..repository import create_payment as persist_payment

logger = logging.getLogger(__name__)


def _caller(token: str) -> tuple[UUID, UserRole]:
    try:
        payload = decode_token(token)
        return UUID(payload["sub"]), UserRole(payload["role"])
    except Exception as exc:
        raise UnauthorizedError("Invalid or expired token") from exc


def _clock(clock: Clock | None) -> Clock:
    return clock or SystemClock()


def _reference(now: datetime) -> str:
    return f"PL-{now:%Y%m%d}-{uuid4().hex[:12].upper()}"


def _reason(reason: str) -> str:
    if len(reason) <= 255:
        return reason
    return f"{reason[:252]}..."


def _release_reason(reason: str | None) -> str:
    if reason is None or not reason.strip():
        return "Payment failed"
    return _reason(reason)


def _response(payment: Payment) -> PaymentResponse:
    return PaymentResponse.model_validate(payment)


def _snapshot(payment: Payment) -> dict[str, object]:
    return _response(payment).model_dump(mode="json")


async def _existing_response(db: AsyncSession, record: IdempotencyRecord) -> PaymentResponse:
    if record.response_snapshot is not None:
        return PaymentResponse.model_validate(record.response_snapshot)
    payment = await get_payment_by_id(db, record.payment_id)
    if payment is None:
        raise NotFoundError("Payment not found", code="PAYMENT_NOT_FOUND")
    return _response(payment)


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


async def _finalize(
    db: AsyncSession,
    record: IdempotencyRecord,
    payment: Payment,
) -> None:
    await update_idempotency_record(db, record, _snapshot(payment))
    await db.commit()


async def _reject(
    db: AsyncSession,
    payment: Payment,
    record: IdempotencyRecord,
    now: datetime,
    reason: str,
    *,
    audit: AuditLogService,
    actor_id: UUID,
) -> PaymentResponse:
    await _transition(db, payment, "on_fraud_failed", now, failure_reason=reason)
    await audit.record(
        action="PAYMENT_REJECTED",
        entity_type="Payment",
        entity_id=payment.id,
        actor_id=actor_id,
        reason=_reason(reason),
    )
    await _finalize(db, record, payment)
    return _response(payment)


def _event_fields(payment: Payment, customer, payable) -> dict[str, object]:
    return {
        "payment_id": payment.id,
        "reference": payment.reference,
        "customer_id": payment.customer_id,
        "customer_phone": customer.phone,
        "customer_email": str(customer.email) if customer.email else None,
        "biller_code": payable.biller_code,
        "amount": payment.amount,
        "fee_amount": payment.fee_amount,
    }


async def inquire_bill(
    db: AsyncSession,
    token: str,
    biller_code: str,
    service_id: UUID,
    fields: Mapping[str, str],
    *,
    biller_provider: BillerAdapterProvider,
    clock: Clock | None = None,
    fee_service: FeeService | None = None,
) -> BillInquiryResponse:
    _caller(token)
    now = _clock(clock).now()
    payable = await get_payable_service(db, service_id)
    if biller_code != payable.biller_code:
        raise NotFoundError("Biller not found", code="BILLER_NOT_FOUND")

    try:
        adapter = biller_provider.get(biller_code)
    except BillerNotSupportedError as exc:
        raise NotFoundError("Biller not found", code="BILLER_NOT_FOUND") from exc

    check_payment_input(payable, payable.service.min_amount, fields)
    inquiry = await adapter.inquire_bill(fields)
    fees = fee_service or build_fee_service(db)
    quote = await fees.quote(service_id, inquiry.bill_amount, now.date())
    return BillInquiryResponse(
        service_id=service_id,
        biller_code=payable.biller_code,
        bill_reference=inquiry.bill_reference,
        customer_name=inquiry.customer_name,
        bill_amount=inquiry.bill_amount,
        fee_amount=quote.fee,
        total_amount=quote.total,
    )


async def _create(
    db: AsyncSession,
    token: str,
    data: PaymentCreateRequest | AgentPaymentCreateRequest,
    *,
    is_agent: bool,
    biller_provider: BillerAdapterProvider,
    publisher: EventPublisher,
    clock: Clock | None,
    fee_service: FeeService | None,
    fraud_chain: FraudChain | None,
    audit_log: AuditLogService | None,
    commission_service: CommissionService | None,
) -> PaymentResponse:
    caller_id, role = _caller(token)
    if is_agent:
        if role is not UserRole.AGENT:
            raise ForbiddenError("Agent access required", code="AGENT_REQUIRED")
        target_customer_id = data.customer_id  # type: ignore[union-attr]
        agent_id: UUID | None = caller_id
    else:
        if role is not UserRole.CUSTOMER:
            raise ForbiddenError("Customer access required", code="CUSTOMER_REQUIRED")
        target_customer_id = caller_id
        agent_id = None

    existing = await get_idempotency_record_by_key(db, data.idempotency_key)
    if existing is not None:
        return await _existing_response(db, existing)

    if is_agent:
        await get_user_by_id(db, caller_id)
    customer = await get_user_by_id(db, target_customer_id)

    now = _clock(clock).now()
    resolved_clock = _clock(clock)
    payable = await get_payable_service(db, data.service_id)
    check_payment_input(payable, data.amount, data.fields)
    fees = fee_service or build_fee_service(db)
    quote = await fees.quote(data.service_id, data.amount, now.date())
    limits = await fees.limits_for(customer.verification.value)
    adapter = biller_provider.get(payable.biller_code)
    audit = audit_log or AuditLogService(db)

    payment = Payment(
        reference=_reference(now),
        idempotency_key=data.idempotency_key,
        customer_id=customer.id,
        agent_id=agent_id,
        service_id=data.service_id,
        bill_reference=data.bill_reference,
        amount=data.amount,
        fee_amount=quote.fee,
        total_amount=quote.total,
        state=PaymentStatus.INITIATED,
        created_at=now,
        updated_at=now,
    )
    payment = await persist_payment(db, payment)
    record = IdempotencyRecord(
        idempotency_key=data.idempotency_key,
        payment_id=payment.id,
        response_snapshot=_snapshot(payment),
    )
    record = await create_idempotency_record(db, record)
    await db.commit()

    if payment.amount < limits.min_payment or payment.amount > limits.max_payment:
        return await _reject(
            db,
            payment,
            record,
            now,
            "LIMIT_OR_FRAUD: Amount is outside the allowed range",
            audit=audit,
            actor_id=caller_id,
        )

    chain = fraud_chain or build_fraud_chain(db, resolved_clock)
    fraud_result = await chain.check(
        FraudRequest(
            user_id=str(customer.id),
            amount=payment.amount,
            verification_level=customer.verification.value,
        )
    )
    if not fraud_result.passed:
        return await _reject(
            db,
            payment,
            record,
            now,
            f"LIMIT_OR_FRAUD: {fraud_result.reason or 'Payment rejected'}",
            audit=audit,
            actor_id=caller_id,
        )

    try:
        await hold(db, customer.id, payment.id, payment.total_amount)
    except BadRequestError as exc:
        if exc.code != "INSUFFICIENT_FUNDS":
            raise
        return await _reject(
            db,
            payment,
            record,
            now,
            f"LIMIT_OR_FRAUD: {exc.message}",
            audit=audit,
            actor_id=caller_id,
        )

    await _transition(db, payment, "on_fraud_passed", now)
    await audit.record(
        action="HOLD",
        entity_type="Payment",
        entity_id=payment.id,
        actor_id=caller_id,
        reason="Funds held for payment",
    )

    await _transition(db, payment, "on_request_sent", now)
    request = BillerPaymentRequest(
        reference=payment.reference,
        fields=data.fields,
        bill_reference=payment.bill_reference,
        amount=payment.amount,
    )
    try:
        result = await adapter.send_payment(request)
    except Exception:
        logger.exception("Biller payment call failed for %s", payment.reference)
        result = BillerResult(outcome=BillerOutcome.TIMEOUT)

    if result.outcome is BillerOutcome.CONFIRMED:
        payment.biller_transaction_id = result.biller_transaction_id
        await _transition(db, payment, "on_biller_confirmed", now)
        await charge(
            db,
            customer.id,
            payment.id,
            payment.total_amount,
            payment.amount,
            payment.fee_amount,
        )
        await audit.record(
            action="CHARGE",
            entity_type="Payment",
            entity_id=payment.id,
            actor_id=caller_id,
            reason="Biller confirmed payment",
        )
        await audit.record(
            action="FEE_INCOME",
            entity_type="Payment",
            entity_id=payment.id,
            actor_id=caller_id,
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
                    actor_id=caller_id,
                    reason="Agent commission earned",
                )
        await audit.record(
            action="PAYMENT_COMPLETED",
            entity_type="Payment",
            entity_id=payment.id,
            actor_id=caller_id,
            reason="Payment completed",
        )
        await _finalize(db, record, payment)
        await publisher.publish(
            PaymentCompleted(
                **_event_fields(payment, customer, payable),
                total=payment.total_amount,
            )
        )
        return _response(payment)

    if result.outcome is BillerOutcome.PENDING:
        await _finalize(db, record, payment)
        return _response(payment)

    if result.outcome is BillerOutcome.TIMEOUT:
        await _transition(db, payment, "on_timeout", now)
        await audit.record(
            action="PAYMENT_UNKNOWN",
            entity_type="Payment",
            entity_id=payment.id,
            actor_id=caller_id,
            reason="Biller response timed out",
        )
        await _finalize(db, record, payment)
        await publisher.publish(
            PaymentUnknown(
                **_event_fields(payment, customer, payable),
                total=payment.total_amount,
            )
        )
        return _response(payment)

    failure_reason = (
        f"BILLER_REFUSED: {result.error_code or result.outcome.value}"
    )
    await _transition(
        db, payment, "on_biller_refused", now, failure_reason=failure_reason
    )
    await release(db, customer.id, payment.id, payment.total_amount)
    await audit.record(
        action="HOLD_RELEASE",
        entity_type="Payment",
        entity_id=payment.id,
        actor_id=caller_id,
        reason=_release_reason(failure_reason),
    )
    await _transition(db, payment, "on_hold_released", now)
    await audit.record(
        action="PAYMENT_FAILED",
        entity_type="Payment",
        entity_id=payment.id,
        actor_id=caller_id,
        reason=_reason(failure_reason),
    )
    await _finalize(db, record, payment)
    await publisher.publish(
        PaymentFailed(
            **_event_fields(payment, customer, payable),
            total=payment.total_amount,
            failure_reason=payment.failure_reason or failure_reason,
        )
    )
    return _response(payment)


async def create_payment(
    db: AsyncSession,
    token: str,
    data: PaymentCreateRequest,
    *,
    biller_provider: BillerAdapterProvider,
    publisher: EventPublisher,
    clock: Clock | None = None,
    fee_service: FeeService | None = None,
    fraud_chain: FraudChain | None = None,
    audit_log: AuditLogService | None = None,
    commission_service: CommissionService | None = None,
) -> PaymentResponse:
    return await _create(
        db,
        token,
        data,
        is_agent=False,
        biller_provider=biller_provider,
        publisher=publisher,
        clock=clock,
        fee_service=fee_service,
        fraud_chain=fraud_chain,
        audit_log=audit_log,
        commission_service=commission_service,
    )


async def create_agent_payment(
    db: AsyncSession,
    token: str,
    data: AgentPaymentCreateRequest,
    *,
    biller_provider: BillerAdapterProvider,
    publisher: EventPublisher,
    clock: Clock | None = None,
    fee_service: FeeService | None = None,
    fraud_chain: FraudChain | None = None,
    audit_log: AuditLogService | None = None,
    commission_service: CommissionService | None = None,
) -> PaymentResponse:
    return await _create(
        db,
        token,
        data,
        is_agent=True,
        biller_provider=biller_provider,
        publisher=publisher,
        clock=clock,
        fee_service=fee_service,
        fraud_chain=fraud_chain,
        audit_log=audit_log,
        commission_service=commission_service,
    )


__all__ = ["create_agent_payment", "create_payment", "inquire_bill"]
