"""merge heads

Revision ID: 64874d505a31
Revises: f81a82ccc132
Create Date: 2026-12-15 23:05:17.682075

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = '64874d505a31'
down_revision: str | None = 'f81a82ccc132'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
