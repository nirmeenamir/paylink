from sqlalchemy import select

from src.identity.service import register

# --------------------------------------------------------------------------
# Test Register
# --------------------------------------------------------------------------


def test_basic_register(db_session, user_sample):

    register(db_session,
             user_sample.name,
             user_sample.phone,
             user_sample.email,
             user_sample.password
             )
    user = db_session.scalars(select(User)).all()

    assert user.size == 1
