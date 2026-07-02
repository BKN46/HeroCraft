"""add admin player operations fields

Revision ID: 0004_admin_player_ops
Revises: 0003_redemption_batches
Create Date: 2026-06-30
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0004_admin_player_ops"
down_revision = "0003_redemption_batches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("is_banned", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("users", "is_banned")

