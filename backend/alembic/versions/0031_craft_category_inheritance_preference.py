"""add craft category inheritance preference

Revision ID: 0031_craft_category_inheritance_preference
Revises: 0030_object_storage_bonus
Create Date: 2026-07-06
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0031_craft_category_inheritance_preference"
down_revision = "0030_object_storage_bonus"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(column["name"] == column_name for column in inspector.get_columns(table_name))


def upgrade() -> None:
    if not _column_exists("users", "craft_category_inheritance_enabled"):
        op.add_column(
            "users",
            sa.Column("craft_category_inheritance_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        )


def downgrade() -> None:
    if _column_exists("users", "craft_category_inheritance_enabled"):
        op.drop_column("users", "craft_category_inheritance_enabled")
