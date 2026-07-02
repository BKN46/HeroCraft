"""add object groups to player preferences

Revision ID: 0023_object_preference_groups
Revises: 0022_player_object_preferences
Create Date: 2026-07-02
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0023_object_preference_groups"
down_revision = "0022_player_object_preferences"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(column["name"] == column_name for column in inspector.get_columns(table_name))


def upgrade() -> None:
    if not _column_exists("player_object_preferences", "object_groups_json"):
        op.add_column(
            "player_object_preferences",
            sa.Column("object_groups_json", sa.Text(), nullable=False, server_default="[]"),
        )


def downgrade() -> None:
    if _column_exists("player_object_preferences", "object_groups_json"):
        op.drop_column("player_object_preferences", "object_groups_json")
