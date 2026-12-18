"""merge heads

Revision ID: b9f4c2d1e6a8
Revises: a7c43e91bd62, 7c2e4f9a1b3d
Create Date: 2026-12-17 14:10:16.027225

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = 'b9f4c2d1e6a8'
down_revision: str | None = ('a7c43e91bd62', '7c2e4f9a1b3d')
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
