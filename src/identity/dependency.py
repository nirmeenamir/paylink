from typing import Annotated
from uuid import UUID

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_session

from .security import get_current_admin, get_current_user

SessionDB = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[str, Depends(get_current_user)]
CurrentAdmin = Annotated[UUID, Depends(get_current_admin)]
