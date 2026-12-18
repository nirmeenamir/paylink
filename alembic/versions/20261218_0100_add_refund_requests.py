"""add refund requests

Revision ID: c3d4e5f6a7b8
Revises: b9f4c2d1e6a8
Create Date: 2026-12-18 01:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = 'c3d4e5f6a7b8'
down_revision: str | None = 'b9f4c2d1e6a8'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_refund_request_status = sa.Enum(
    'PENDING', 'APPROVED', 'REJECTED', name='refund_request_status'
)


def upgrade() -> None:
    op.create_table(
        'refund_requests',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('payment_id', sa.Uuid(), nullable=False),
        sa.Column('customer_id', sa.Uuid(), nullable=False),
        sa.Column('amount', sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column('reason', sa.String(length=255), nullable=False),
        sa.Column(
            'status',
            _refund_request_status,
            server_default='PENDING',
            nullable=False,
        ),
        sa.Column(
            'requested_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('reviewer_id', sa.Uuid(), nullable=True),
        sa.Column('decision_reason', sa.String(length=255), nullable=True),
        sa.Column('refund_ledger_entry_id', sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ['customer_id'], ['users.id'],
            name=op.f('fk_refund_requests_customer_id_users'),
        ),
        sa.ForeignKeyConstraint(
            ['payment_id'], ['payments.id'],
            name=op.f('fk_refund_requests_payment_id_payments'),
        ),
        sa.ForeignKeyConstraint(
            ['reviewer_id'], ['users.id'],
            name=op.f('fk_refund_requests_reviewer_id_users'),
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_refund_requests')),
    )
    op.create_index(
        op.f('ix_refund_requests_customer_id'),
        'refund_requests',
        ['customer_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_refund_requests_payment_id'),
        'refund_requests',
        ['payment_id'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f('ix_refund_requests_payment_id'), table_name='refund_requests'
    )
    op.drop_index(
        op.f('ix_refund_requests_customer_id'), table_name='refund_requests'
    )
    op.drop_table('refund_requests')
    _refund_request_status.drop(op.get_bind(), checkfirst=True)
