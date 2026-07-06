"""add object storage bonus

Revision ID: 0030_object_storage_bonus
Revises: 0029_normalize_stamina_reserve_start
Create Date: 2026-07-06
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0030_object_storage_bonus"
down_revision = "0029_normalize_stamina_reserve_start"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(column["name"] == column_name for column in inspector.get_columns(table_name))


def upgrade() -> None:
    if not _column_exists("users", "object_storage_bonus"):
        op.add_column("users", sa.Column("object_storage_bonus", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    if _column_exists("users", "object_storage_bonus"):
        op.drop_column("users", "object_storage_bonus")
