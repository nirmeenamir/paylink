"""Biller catalog API (FR-6, FR-7). The answers follow src/biller_catalog/schema.py."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, status

from src.biller_catalog import service
from src.biller_catalog.schema import (
    BillerCreate,
    BillerRead,
    BillerUpdate,
    FieldCreate,
    FieldRead,
    ReasonBody,
    ServiceCreate,
    ServiceRead,
    ServiceUpdate,
)
from src.identity.dependency import CurrentUser, SessionDB

catalog_router = APIRouter(tags=["billers"])

@catalog_router.get("/billers", response_model=list[BillerRead])
async def list_billers(
    session: SessionDB, token: CurrentUser, include_inactive: bool = False
) -> list[BillerRead]:
    return await service.list_billers(session, token=token, include_inactive=include_inactive)

@catalog_router.post("/billers", response_model=BillerRead, status_code=status.HTTP_201_CREATED)
async def create_biller(body: BillerCreate, session: SessionDB, token: CurrentUser) -> BillerRead:
    return await service.create_biller(session, body, token=token)

@catalog_router.patch("/billers/{code}", response_model=BillerRead)
async def update_biller(
    code: str, body: BillerUpdate, session: SessionDB, token: CurrentUser
) -> BillerRead:
    return await service.update_biller(session, code, body, token=token)

@catalog_router.post("/billers/{code}/disable", response_model=BillerRead)
async def disable_biller(
    code: str, body: ReasonBody, session: SessionDB, token: CurrentUser
) -> BillerRead:
    return await service.set_biller_active(
        session, code, False, token=token, reason=body.reason
    )

@catalog_router.post("/billers/{code}/enable", response_model=BillerRead)
async def enable_biller(
    code: str, body: ReasonBody, session: SessionDB, token: CurrentUser
) -> BillerRead:
    return await service.set_biller_active(session, code, True, token=token, reason=body.reason)

@catalog_router.get("/billers/{code}/services", response_model=list[ServiceRead])
async def list_services(code: str, session: SessionDB, token: CurrentUser) -> list[ServiceRead]:
    return await service.list_services(session, code, token=token)

@catalog_router.post(
    "/billers/{code}/services",
    response_model=ServiceRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_service(
    code: str, body: ServiceCreate, session: SessionDB, token: CurrentUser
) -> ServiceRead:
    return await service.create_service(session, code, body, token=token)

@catalog_router.patch("/services/{service_id}", response_model=ServiceRead)
async def update_service(
    service_id: UUID, body: ServiceUpdate, session: SessionDB, token: CurrentUser
) -> ServiceRead:
    return await service.update_service(session, service_id, body, token=token)

@catalog_router.post("/services/{service_id}/disable", response_model=ServiceRead)
async def disable_service(
    service_id: UUID, body: ReasonBody, session: SessionDB, token: CurrentUser
) -> ServiceRead:
    return await service.set_service_active(
        session, service_id, False, token=token, reason=body.reason
    )

@catalog_router.post("/services/{service_id}/enable", response_model=ServiceRead)
async def enable_service(
    service_id: UUID, body: ReasonBody, session: SessionDB, token: CurrentUser
) -> ServiceRead:
    return await service.set_service_active(
        session, service_id, True, token=token, reason=body.reason
    )

@catalog_router.post(
    "/services/{service_id}/fields",
    response_model=FieldRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_field(
    service_id: UUID, body: FieldCreate, session: SessionDB, token: CurrentUser
) -> FieldRead:
    return await service.add_field(session, service_id, body, token=token)
