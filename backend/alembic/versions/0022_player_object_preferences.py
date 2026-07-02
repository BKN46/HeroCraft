"""add player object preferences

Revision ID: 0022_player_object_preferences
Revises: 0021_nullable_admin_audit_user
Create Date: 2026-07-02
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0022_player_object_preferences"
down_revision = "0021_nullable_admin_audit_user"
branch_labels = None
depends_on = None


def _table_exists(table_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return table_name in inspector.get_table_names()


def upgrade() -> None:
    if _table_exists("player_object_preferences"):
        return
    op.create_table(
        "player_object_preferences",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("category_tab_order_json", sa.Text(), nullable=False),
        sa.Column("object_order_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("user_id"),
    )


def downgrade() -> None:
    if _table_exists("player_object_preferences"):
        op.drop_table("player_object_preferences")
