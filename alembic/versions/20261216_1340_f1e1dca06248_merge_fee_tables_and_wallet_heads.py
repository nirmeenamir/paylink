"""merge fee tables and wallet heads

Revision ID: f1e1dca06248
Revises: c15401fc50c9, 9b66cbd4c809
Create Date: 2026-12-16 13:40:21.280828

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = 'f1e1dca06248'
down_revision: str | None = ('c15401fc50c9', '9b66cbd4c809')
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
