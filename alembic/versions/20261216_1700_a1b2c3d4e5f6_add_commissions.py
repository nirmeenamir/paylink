"""add commissions

Revision ID: a1b2c3d4e5f6
Revises: 80b611d57904
Create Date: 2026-12-16 17:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = 'a1b2c3d4e5f6'
down_revision: str | None = '80b611d57904'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('commissions',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('payment_id', sa.Uuid(), nullable=False),
    sa.Column('agent_id', sa.Uuid(), nullable=False),
    sa.Column('amount', sa.Numeric(precision=18, scale=2), nullable=False),
    sa.Column('rate', sa.Numeric(precision=5, scale=4), nullable=False),
    sa.CheckConstraint('amount >= 0', name=op.f('ck_commissions_amount_non_negative')),
    sa.CheckConstraint('rate >= 0 AND rate <= 1', name=op.f('ck_commissions_rate_range')),
    sa.ForeignKeyConstraint(['agent_id'], ['users.id'], name=op.f('fk_commissions_agent_id_users')),
    sa.ForeignKeyConstraint(['payment_id'], ['payments.id'], name=op.f('fk_commissions_payment_id_payments')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_commissions')),
    sa.UniqueConstraint('payment_id', name=op.f('uq_commissions_payment_id'))
    )


def downgrade() -> None:
    op.drop_table('commissions')
