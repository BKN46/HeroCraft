"""add redemption code batches

Revision ID: 0003_redemption_batches
Revises: 0002_seasons_leaderboards
Create Date: 2026-06-30
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_redemption_batches"
down_revision = "0002_seasons_leaderboards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "redemption_code_batches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("batch", sa.String(length=80), nullable=False),
        sa.Column("note", sa.String(length=240), nullable=True),
        sa.Column("reward_chances", sa.Integer(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("disabled", sa.Boolean(), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("batch"),
    )
    op.create_index("ix_redemption_code_batches_batch", "redemption_code_batches", ["batch"])


def downgrade() -> None:
    op.drop_table("redemption_code_batches")

