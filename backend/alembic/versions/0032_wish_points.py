"""add wish points

Revision ID: 0032_wish_points
Revises: 0031_craft_category_inheritance_preference
Create Date: 2026-07-07
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0032_wish_points"
down_revision = "0031_craft_category_inheritance_preference"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(column["name"] == column_name for column in inspector.get_columns(table_name))


def upgrade() -> None:
    if not _column_exists("users", "wish_points"):
        op.add_column("users", sa.Column("wish_points", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    if _column_exists("users", "wish_points"):
        op.drop_column("users", "wish_points")
