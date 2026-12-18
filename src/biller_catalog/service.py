
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.biller_catalog.domain.catalog import (
    Biller,
    BillerService,
    ServiceField,
    check_fields,
)
from src.biller_catalog.models import BillerModel, BillerServiceModel, ServiceFieldModel
from src.biller_catalog.schema import (
    BillerCreate,
    BillerRead,
    BillerUpdate,
    FieldCreate,
    FieldRead,
    ServiceCreate,
    ServiceRead,
    ServiceUpdate,
)
from src.identity.models import UserRole
from src.identity.security import decode_token
from src.shared.audit import AuditLogService
from src.shared.errors import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    UnprocessableEntityError,
)
from src.shared.money import Money

# --- who is calling ----------------------------------------------------------

def _caller(token: str) -> tuple[UUID, UserRole]:
    try:
        payload = decode_token(token)
        return UUID(payload["sub"]), UserRole(payload["role"])
    except Exception as exc:
        raise UnauthorizedError("Invalid or expired token") from exc

def _admin(token: str) -> UUID:
    user_id, role = _caller(token)
    if role != UserRole.ADMIN:
        raise ForbiddenError("Admin access required", code="ADMIN_REQUIRED")
    return user_id

def _invalid(exc: ValueError, code: str) -> UnprocessableEntityError:
    return UnprocessableEntityError(str(exc), code=code)

# --- loading -------------------------------------------------------------------

async def _biller(session: AsyncSession, code: str) -> BillerModel:
    biller = await session.scalar(select(BillerModel).where(BillerModel.code == code))
    if biller is None:
        raise NotFoundError("Biller not found", code="BILLER_NOT_FOUND")
    return biller

async def _service(session: AsyncSession, service_id: UUID) -> BillerServiceModel:
    service = await session.get(BillerServiceModel, service_id)
    if service is None:
        raise NotFoundError("Service not found", code="SERVICE_NOT_FOUND")
    return service

async def _fields(session: AsyncSession, service_id: UUID) -> list[ServiceFieldModel]:
    result = await session.scalars(
        select(ServiceFieldModel)
        .where(ServiceFieldModel.service_id == service_id)
        .order_by(ServiceFieldModel.field_name)
    )
    return list(result)

async def _service_read(
    session: AsyncSession, service: BillerServiceModel, biller_code: str
) -> ServiceRead:
    return ServiceRead(
        id=service.id,
        biller_code=biller_code,
        name=service.name,
        min_amount=service.min_amount,
        max_amount=service.max_amount,
        is_active=service.is_active,
        has_inquiry=service.has_inquiry,
        fields=[FieldRead.model_validate(f) for f in await _fields(session, service.id)],
    )

async def _audit(
    session: AsyncSession,
    *,
    actor: UUID,
    action: str,
    entity_type: str,
    entity_id: UUID,
    reason: str | None = None,
) -> None:
    await AuditLogService(session).record(
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_id=actor,
        reason=reason,
    )

# --- billers (FR-6, FR-7) ---------------------------------------------------------

async def list_billers(
    session: AsyncSession, *, token: str, include_inactive: bool = False
) -> list[BillerRead]:
    _, role = _caller(token)
    query = select(BillerModel).order_by(BillerModel.code)
    if not (include_inactive and role == UserRole.ADMIN):
        query = query.where(BillerModel.is_active.is_(True))
    return [BillerRead.model_validate(b) for b in await session.scalars(query)]

async def create_biller(session: AsyncSession, data: BillerCreate, *, token: str) -> BillerRead:
    actor = _admin(token)
    try:
        Biller(code=data.code, name=data.name, protocol=data.protocol)
    except ValueError as exc:
        raise _invalid(exc, "INVALID_BILLER") from exc
    if await session.scalar(select(BillerModel.id).where(BillerModel.code == data.code)):
        raise ConflictError("A biller with this code already exists", code="BILLER_CODE_EXISTS")

    biller = BillerModel(code=data.code, name=data.name, protocol=data.protocol)
    session.add(biller)
    await session.flush()
    await _audit(
        session, actor=actor, action="BILLER_CREATED", entity_type="Biller", entity_id=biller.id
    )
    await session.commit()
    return BillerRead.model_validate(biller)

async def update_biller(
    session: AsyncSession, code: str, data: BillerUpdate, *, token: str
) -> BillerRead:
    actor = _admin(token)
    biller = await _biller(session, code)
    name = data.name if data.name is not None else biller.name
    protocol = data.protocol if data.protocol is not None else biller.protocol
    try:
        Biller(code=biller.code, name=name, protocol=protocol)
    except ValueError as exc:
        raise _invalid(exc, "INVALID_BILLER") from exc

    biller.name, biller.protocol = name, protocol
    await _audit(
        session, actor=actor, action="BILLER_UPDATED", entity_type="Biller", entity_id=biller.id
    )
    await session.commit()
    return BillerRead.model_validate(biller)

async def set_biller_active(
    session: AsyncSession, code: str, active: bool, *, token: str, reason: str
) -> BillerRead:
    actor = _admin(token)
    biller = await _biller(session, code)
    if biller.is_active == active:
        state = "enabled" if active else "disabled"
        raise ConflictError(f"Biller is already {state}", code="BILLER_STATE_UNCHANGED")

    biller.is_active = active
    await _audit(
        session,
        actor=actor,
        action="BILLER_ENABLED" if active else "BILLER_DISABLED",
        entity_type="Biller",
        entity_id=biller.id,
        reason=reason,
    )
    await session.commit()
    return BillerRead.model_validate(biller)

# --- services and fields (FR-6, FR-7) -------------------------------------------

async def list_services(
    session: AsyncSession, biller_code: str, *, token: str
) -> list[ServiceRead]:
    _, role = _caller(token)
    biller = await _biller(session, biller_code)
    is_admin = role == UserRole.ADMIN
    if not biller.is_active and not is_admin:
        raise NotFoundError("Biller not found", code="BILLER_NOT_FOUND")

    query = (
        select(BillerServiceModel)
        .where(BillerServiceModel.biller_id == biller.id)
        .order_by(BillerServiceModel.name)
    )
    if not is_admin:
        query = query.where(BillerServiceModel.is_active.is_(True))
    return [await _service_read(session, s, biller.code) for s in await session.scalars(query)]

def _domain_fields(items: list[FieldCreate]) -> list[ServiceField]:
    return [
        ServiceField(
            field_name=item.field_name,
            field_label=item.field_label,
            is_required=item.is_required,
            validation_pattern=item.validation_pattern,
        )
        for item in items
    ]

async def create_service(
    session: AsyncSession, biller_code: str, data: ServiceCreate, *, token: str
) -> ServiceRead:
    actor = _admin(token)
    biller = await _biller(session, biller_code)
    try:
        BillerService(
            name=data.name,
            min_amount=data.min_amount,
            max_amount=data.max_amount,
            has_inquiry=data.has_inquiry,
        )
        _domain_fields(data.fields)
    except ValueError as exc:
        raise _invalid(exc, "INVALID_SERVICE") from exc
    names = [f.field_name for f in data.fields]
    if len(names) != len(set(names)):
        raise UnprocessableEntityError("Field names must be unique", code="INVALID_SERVICE")

    service = BillerServiceModel(
        biller_id=biller.id,
        name=data.name,
        min_amount=data.min_amount,
        max_amount=data.max_amount,
        has_inquiry=data.has_inquiry,
    )
    session.add(service)
    await session.flush()
    for item in data.fields:
        session.add(
            ServiceFieldModel(
                service_id=service.id,
                field_name=item.field_name,
                field_label=item.field_label,
                is_required=item.is_required,
                validation_pattern=item.validation_pattern,
            )
        )
    await session.flush()
    await _audit(
        session,
        actor=actor,
        action="SERVICE_CREATED",
        entity_type="BillerService",
        entity_id=service.id,
    )
    await session.commit()
    return await _service_read(session, service, biller.code)

async def update_service(
    session: AsyncSession, service_id: UUID, data: ServiceUpdate, *, token: str
) -> ServiceRead:
    actor = _admin(token)
    service = await _service(session, service_id)
    name = data.name if data.name is not None else service.name
    min_amount = data.min_amount if data.min_amount is not None else service.min_amount
    max_amount = data.max_amount if data.max_amount is not None else service.max_amount
    try:
        BillerService(
            name=name,
            min_amount=min_amount,
            max_amount=max_amount,
            has_inquiry=service.has_inquiry,
        )
    except ValueError as exc:
        raise _invalid(exc, "INVALID_SERVICE") from exc

    service.name, service.min_amount, service.max_amount = name, min_amount, max_amount
    await _audit(
        session,
        actor=actor,
        action="SERVICE_UPDATED",
        entity_type="BillerService",
        entity_id=service.id,
    )
    await session.commit()
    biller = await session.get(BillerModel, service.biller_id)
    return await _service_read(session, service, biller.code)

async def set_service_active(
    session: AsyncSession, service_id: UUID, active: bool, *, token: str, reason: str
) -> ServiceRead:
    actor = _admin(token)
    service = await _service(session, service_id)
    if service.is_active == active:
        state = "enabled" if active else "disabled"
        raise ConflictError(f"Service is already {state}", code="SERVICE_STATE_UNCHANGED")

    service.is_active = active
    await _audit(
        session,
        actor=actor,
        action="SERVICE_ENABLED" if active else "SERVICE_DISABLED",
        entity_type="BillerService",
        entity_id=service.id,
        reason=reason,
    )
    await session.commit()
    biller = await session.get(BillerModel, service.biller_id)
    return await _service_read(session, service, biller.code)

async def add_field(
    session: AsyncSession, service_id: UUID, data: FieldCreate, *, token: str
) -> FieldRead:
    actor = _admin(token)
    service = await _service(session, service_id)
    try:
        ServiceField(
            field_name=data.field_name,
            field_label=data.field_label,
            is_required=data.is_required,
            validation_pattern=data.validation_pattern,
        )
    except ValueError as exc:
        raise _invalid(exc, "INVALID_FIELD_DEFINITION") from exc
    existing = await session.scalar(
        select(ServiceFieldModel.id).where(
            ServiceFieldModel.service_id == service.id,
            ServiceFieldModel.field_name == data.field_name,
        )
    )
    if existing:
        raise ConflictError("This service already has this field", code="FIELD_EXISTS")

    field = ServiceFieldModel(
        service_id=service.id,
        field_name=data.field_name,
        field_label=data.field_label,
        is_required=data.is_required,
        validation_pattern=data.validation_pattern,
    )
    session.add(field)
    await session.flush()
    await _audit(
        session,
        actor=actor,
        action="SERVICE_FIELD_ADDED",
        entity_type="ServiceField",
        entity_id=field.id,
    )
    await session.commit()
    return FieldRead.model_validate(field)

# --- what Payment asks before it takes any money ----------------------------------

@dataclass(frozen=True, slots=True)
class PayableService:
    service_id: UUID
    biller_code: str
    service: BillerService
    fields: tuple[ServiceField, ...]

async def get_payable_service(session: AsyncSession, service_id: UUID) -> PayableService:
    """The service a customer wants to pay, or a clear error when it cannot be
    paid (unknown, or switched off)."""
    row = await _service(session, service_id)
    biller_row = await session.get(BillerModel, row.biller_id)
    service = row.to_domain()
    if not service.is_payable(biller_row.to_domain()):
        raise ConflictError("This service is not available now", code="SERVICE_DISABLED")
    return PayableService(
        service_id=row.id,
        biller_code=biller_row.code,
        service=service,
        fields=tuple(f.to_domain() for f in await _fields(session, row.id)),
    )

async def get_biller_code(session: AsyncSession, service_id: UUID) -> str:
    """The biller code for an existing service, regardless of its current
    availability. Used when reporting on payments already in progress."""
    row = await _service(session, service_id)
    biller_row = await session.get(BillerModel, row.biller_id)
    if biller_row is None:
        raise NotFoundError("Biller not found", code="BILLER_NOT_FOUND")
    return biller_row.code

def check_payment_input(
    payable: PayableService, amount: Money, values: Mapping[str, str]
) -> None:
    """Check the amount and the customer's input fields. Raises a clear error;
    returns nothing when everything is acceptable."""
    if not payable.service.accepts(amount):
        details: dict[str, Any] = {
            "min_amount": str(payable.service.min_amount),
            "max_amount": str(payable.service.max_amount),
        }
        raise BadRequestError(
            "Amount is outside the allowed range for this service",
            code="AMOUNT_NOT_ALLOWED",
            details=details,
        )
    problems = check_fields(payable.fields, values)
    if problems:
        raise UnprocessableEntityError(
            "Some input fields are missing or invalid",
            code="INVALID_INPUT_FIELDS",
            details=[{"field": p.field_name, "problem": p.code} for p in problems],
        )
