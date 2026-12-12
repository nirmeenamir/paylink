from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_session

from .security import get_current_user

SessionDB = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[AsyncSession, Depends(get_current_user)]
