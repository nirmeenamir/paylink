"""add reconciliation tables

Revision ID: a7c43e91bd62
Revises: a1b2c3d4e5f6
Create Date: 2026-12-16 15:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a7c43e91bd62"
down_revision: str | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "reconciliation_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("report_date", sa.Date(), nullable=False),
        sa.Column("biller_code", sa.String(length=32), nullable=False),
        sa.Column(
            "matched_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "difference_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reconciliation_reports")),
    )
    op.create_index(
        op.f("ix_reconciliation_reports_biller_date"),
        "reconciliation_reports",
        ["biller_code", "report_date"],
        unique=False,
    )

    op.create_table(
        "settlement_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("biller_code", sa.String(length=32), nullable=False),
        sa.Column("biller_transaction_id", sa.String(length=128), nullable=False),
        sa.Column("reference", sa.String(length=64), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("settlement_date", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["reconciliation_reports.id"],
            name=op.f(
                "fk_settlement_records_report_id_reconciliation_reports"
            ),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_settlement_records")),
    )
    op.create_index(
        op.f("ix_settlement_records_report_id"),
        "settlement_records",
        ["report_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_settlement_records_biller_transaction_id"),
        "settlement_records",
        ["biller_transaction_id"],
        unique=False,
    )

    op.create_table(
        "reconciliation_differences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("payment_id", sa.Uuid(), nullable=True),
        sa.Column("biller_transaction_id", sa.String(length=128), nullable=True),
        sa.Column("difference_type", sa.String(length=64), nullable=False),
        sa.Column("details", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["reconciliation_reports.id"],
            name=op.f(
                "fk_reconciliation_differences_report_id_reconciliation_reports"
            ),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name=op.f("pk_reconciliation_differences"),
        ),
    )
    op.create_index(
        op.f("ix_reconciliation_differences_report_id"),
        "reconciliation_differences",
        ["report_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_reconciliation_differences_report_id"),
        table_name="reconciliation_differences",
    )
    op.drop_table("reconciliation_differences")
    op.drop_index(
        op.f("ix_settlement_records_biller_transaction_id"),
        table_name="settlement_records",
    )
    op.drop_index(
        op.f("ix_settlement_records_report_id"),
        table_name="settlement_records",
    )
    op.drop_table("settlement_records")
    op.drop_index(
        op.f("ix_reconciliation_reports_biller_date"),
        table_name="reconciliation_reports",
    )
    op.drop_table("reconciliation_reports")
