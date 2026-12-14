from uuid import UUID

from fastapi import APIRouter

from .dependency import CurrentUser, SessionDB
from .schema import LoginRequest, UserCreate, UserResponse

auth_router = APIRouter(prefix="/auth", tags=["auth"])
user_router = APIRouter(prefix="/user", tags=["user"])


@auth_router.post("/register")
async def register(data: UserCreate,  db: SessionDB) -> UserResponse:
    return None


@auth_router.post("/login")
async def login(data: LoginRequest, db: SessionDB):
    return {"status": "login"}


@user_router.get("/me")
async def read_me(data: CurrentUser, db: SessionDB):
    return None


@user_router.get("/{user_id}")
async def read_user(user_id: UUID):
    return None


@user_router.post("/{user_id}/activate")
async def activate_user():
    return None


@user_router.post("/{user_id}/block")
async def block_user():
    return None


@user_router.post("/{user_id}/unblock")
async def unblock_user():
    return None


@user_router.post("/{user_id}/verify")
async def verify_user():
    return None


identity_router = APIRouter()
identity_router.include_router(auth_router)
identity_router.include_router(user_router)
