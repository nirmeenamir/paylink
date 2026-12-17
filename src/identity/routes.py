from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, Body
from pydantic import EmailStr

from .dependency import CurrentAdmin, CurrentUser, SessionDB
from .schema import BlockRequest, LoginRequest, ReadUser, Token, UserResponse
from .service import (
    block_user as block_user_service,
)
from .service import (
    get_user as get_user_service,
)
from .service import (
    login as login_service,
)
from .service import (
    register as register_service,
)
from .service import (
    unblock_user as unblock_user_service,
)
from .service import (
    verify_user as verify_user_service,
)

auth_router = APIRouter(prefix="/api/auth", tags=["auth"])
user_router = APIRouter(prefix="/api/user", tags=["user"])


@auth_router.post("/register")
async def register(
    db: SessionDB,
    name: str,
    phone: str,
    email: EmailStr,
    password: str,
) -> tuple[Token, UserResponse]:
    return await register_service(db, name, phone, email, password)


@auth_router.post("/login")
async def login(
    data: LoginRequest, db: SessionDB
) -> tuple[Token, UserResponse]:
    return await login_service(db, data.phone, data.password)


@user_router.get("/me")
async def read_me(token: CurrentUser, db: SessionDB) -> ReadUser:
    return await get_user_service(db, None, token=token)


@user_router.get("/{user_id}")
async def read_user(
    user_id: UUID,
    db: SessionDB,
    token: CurrentUser,
) -> ReadUser:
    return await get_user_service(db, user_id, token=token)


@user_router.post("/{user_id}/block")
async def block_user(
    user_id: UUID,
    db: SessionDB,
    admin_id: CurrentAdmin,
    data: BlockRequest,
) -> UserResponse:
    duration = (
        timedelta(minutes=data.duration_minutes)
        if data.duration_minutes is not None
        else None
    )
    response = await block_user_service(
        db,
        user_id,
        actor_id=admin_id,
        reason=data.reason,
        duration=duration,
    )
    await db.commit()
    return response


@user_router.post("/{user_id}/unblock")
async def unblock_user(
    user_id: UUID,
    db: SessionDB,
    token: CurrentUser,
    reason: str = Body(..., embed=True),
) -> UserResponse:
    return await unblock_user_service(db, user_id, token=token, reason=reason)


@user_router.post("/{user_id}/verify")
async def verify_user(
    user_id: UUID,
    db: SessionDB,
    token: CurrentUser,
) -> UserResponse:
    return await verify_user_service(db, user_id, token=token)


identity_router = APIRouter()
identity_router.include_router(auth_router)
identity_router.include_router(user_router)
