import pytest
from sqlalchemy import select

from src.identity.models import User
from src.identity.service import register


@pytest.mark.asyncio
async def test_basic_register(db_session, user_sample):
    await register(
        db_session,
        user_sample.name,
        user_sample.phone,
        user_sample.email,
        user_sample.password,
    )

    users = (await db_session.scalars(select(User))).all()

    assert len(users) == 1
    assert users[0].name == user_sample.name
    assert users[0].email == user_sample.email
