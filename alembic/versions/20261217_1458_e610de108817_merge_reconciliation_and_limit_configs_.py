"""merge reconciliation and limit configs heads

Revision ID: e610de108817
Revises: a7c43e91bd62, 7c2e4f9a1b3d
Create Date: 2026-12-17 14:58:47.929105

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = 'e610de108817'
down_revision: str | None = ('a7c43e91bd62', '7c2e4f9a1b3d')
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
