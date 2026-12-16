"""merge heads

Revision ID: 9b66cbd4c809
Revises: c4a7e2d9b1f3, 64874d505a31
Create Date: 2026-12-15 23:15:15.171846

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = '9b66cbd4c809'
down_revision: str | None = ('c4a7e2d9b1f3', '64874d505a31')
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
