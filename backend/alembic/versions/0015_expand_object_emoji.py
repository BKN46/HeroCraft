"""expand object emoji length

Revision ID: 0015_expand_object_emoji
Revises: 0014_daily_contests
Create Date: 2026-07-01
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0015_expand_object_emoji"
down_revision = "0014_daily_contests"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("objects") as batch_op:
        batch_op.alter_column(
            "emoji",
            existing_type=sa.String(length=16),
            type_=sa.String(length=64),
            existing_nullable=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("objects") as batch_op:
        batch_op.alter_column(
            "emoji",
            existing_type=sa.String(length=64),
            type_=sa.String(length=16),
            existing_nullable=False,
        )
