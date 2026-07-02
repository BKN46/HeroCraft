"""expand battle summary length

Revision ID: 0012_battle_summary_500
Revises: 0011_recipe_operations
Create Date: 2026-07-01
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0012_battle_summary_500"
down_revision = "0011_recipe_operations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("battles") as batch_op:
        batch_op.alter_column(
            "summary",
            existing_type=sa.String(length=420),
            type_=sa.String(length=500),
            existing_nullable=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("battles") as batch_op:
        batch_op.alter_column(
            "summary",
            existing_type=sa.String(length=500),
            type_=sa.String(length=420),
            existing_nullable=False,
        )
