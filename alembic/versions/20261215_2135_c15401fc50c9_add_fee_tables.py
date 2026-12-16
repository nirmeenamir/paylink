"""add fee tables

Revision ID: c15401fc50c9
Revises: c4a7e2d9b1f3
Create Date: 2026-12-15 21:35:12.310633

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = 'c15401fc50c9'
down_revision: str | None = 'c4a7e2d9b1f3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('limit_configs',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('verification_level', sa.String(length=16), nullable=False),
    sa.Column('daily_limit', sa.Numeric(precision=18, scale=2), nullable=False),
    sa.Column('min_payment', sa.Numeric(precision=18, scale=2), nullable=False),
    sa.Column('max_payment', sa.Numeric(precision=18, scale=2), nullable=False),
    sa.CheckConstraint("verification_level IN ('basic', 'verified')", name=op.f('ck_limit_configs_level_known')),
    sa.CheckConstraint('daily_limit > 0', name=op.f('ck_limit_configs_daily_limit_positive')),
    sa.CheckConstraint('max_payment >= min_payment', name=op.f('ck_limit_configs_payment_range')),
    sa.CheckConstraint('min_payment > 0', name=op.f('ck_limit_configs_min_payment_positive')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_limit_configs')),
    sa.UniqueConstraint('verification_level', name=op.f('uq_limit_configs_verification_level'))
    )
    op.create_table('fee_rules',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('service_id', sa.Uuid(), nullable=False),
    sa.Column('fee_type', sa.Enum('fixed', 'percentage', 'tiered', name='fee_type'), nullable=False),
    sa.Column('fixed_amount', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('percentage', sa.Numeric(precision=5, scale=2), nullable=True),
    sa.Column('min_fee', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('tier_threshold', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('tier_low_fee', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('tier_high_fee', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('promo_start', sa.Date(), nullable=True),
    sa.Column('promo_end', sa.Date(), nullable=True),
    sa.CheckConstraint('(promo_start IS NULL AND promo_end IS NULL) OR (promo_start IS NOT NULL AND promo_end IS NOT NULL AND promo_end >= promo_start)', name=op.f('ck_fee_rules_promo_dates')),
    sa.CheckConstraint('percentage >= 0 AND percentage <= 100', name=op.f('ck_fee_rules_percentage_range')),
    sa.ForeignKeyConstraint(['service_id'], ['biller_services.id'], name=op.f('fk_fee_rules_service_id_biller_services')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_fee_rules')),
    sa.UniqueConstraint('service_id', name=op.f('uq_fee_rules_service_id'))
    )


def downgrade() -> None:
    op.drop_table('fee_rules')
    op.drop_table('limit_configs')
    sa.Enum(name='fee_type').drop(op.get_bind(), checkfirst=True)
