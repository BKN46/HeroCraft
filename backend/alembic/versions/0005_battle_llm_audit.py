"""add battle llm audit fields

Revision ID: 0005_battle_llm_audit
Revises: 0004_admin_player_ops
Create Date: 2026-06-30
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0005_battle_llm_audit"
down_revision = "0004_admin_player_ops"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("battles", sa.Column("llm_raw_response", sa.Text(), nullable=True))
    op.add_column("battles", sa.Column("llm_latency_ms", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("battles", "llm_latency_ms")
    op.drop_column("battles", "llm_raw_response")
