"""seed limit_configs with the basic and verified limits

Revision ID: 7c2e4f9a1b3d
Revises: a7c43e91bd62
Create Date: 2026-12-17 16:00:00.000000

"""
from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa

from alembic import op


revision: str = '7c2e4f9a1b3d'
down_revision: str | None = 'a7c43e91bd62'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SEEDED_LIMITS = (
    {
        'id': UUID('00000000-0000-4000-8000-000000000001'),
        'verification_level': 'basic',
        'daily_limit': Decimal('5000.00'),
        'min_payment': Decimal('5.00'),
        'max_payment': Decimal('10000.00'),
    },
    {
        'id': UUID('00000000-0000-4000-8000-000000000002'),
        'verification_level': 'verified',
        'daily_limit': Decimal('30000.00'),
        'min_payment': Decimal('5.00'),
        'max_payment': Decimal('10000.00'),
    },
)


def _limit_configs_table():
    return sa.table(
        'limit_configs',
        sa.column('id', sa.Uuid()),
        sa.column('verification_level', sa.String(length=16)),
        sa.column('daily_limit', sa.Numeric(precision=18, scale=2)),
        sa.column('min_payment', sa.Numeric(precision=18, scale=2)),
        sa.column('max_payment', sa.Numeric(precision=18, scale=2)),
    )


def upgrade() -> None:
    op.bulk_insert(
        _limit_configs_table(),
        [dict(limit) for limit in _SEEDED_LIMITS],
    )


def downgrade() -> None:
    limit_configs = _limit_configs_table()
    op.execute(
        limit_configs.delete().where(
            limit_configs.c.id.in_([limit['id'] for limit in _SEEDED_LIMITS])
        )
    )
