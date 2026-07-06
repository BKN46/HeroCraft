"""add stamina reserve

Revision ID: 0028_stamina_reserve
Revises: 0027_object_sources_and_easter_eggs
Create Date: 2026-07-04
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0028_stamina_reserve"
down_revision = "0027_object_sources_and_easter_eggs"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(column["name"] == column_name for column in inspector.get_columns(table_name))


def upgrade() -> None:
    if not _column_exists("users", "stamina_reserve"):
        op.add_column("users", sa.Column("stamina_reserve", sa.Integer(), nullable=False, server_default="0"))
        op.execute("UPDATE users SET stamina_updated_at = CURRENT_TIMESTAMP WHERE stamina >= 30")


def downgrade() -> None:
    if _column_exists("users", "stamina_reserve"):
        op.drop_column("users", "stamina_reserve")
