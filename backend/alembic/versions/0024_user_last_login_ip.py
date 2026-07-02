"""add user last login ip

Revision ID: 0024_user_last_login_ip
Revises: 0023_object_preference_groups
Create Date: 2026-07-02
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0024_user_last_login_ip"
down_revision = "0023_object_preference_groups"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(column["name"] == column_name for column in inspector.get_columns(table_name))


def _index_exists(table_name: str, index_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(index["name"] == index_name for index in inspector.get_indexes(table_name))


def upgrade() -> None:
    if not _column_exists("users", "last_login_ip"):
        op.add_column("users", sa.Column("last_login_ip", sa.String(length=64), nullable=True))
    if not _index_exists("users", "ix_users_last_login_ip"):
        op.create_index("ix_users_last_login_ip", "users", ["last_login_ip"])


def downgrade() -> None:
    if _index_exists("users", "ix_users_last_login_ip"):
        op.drop_index("ix_users_last_login_ip", table_name="users")
    if _column_exists("users", "last_login_ip"):
        op.drop_column("users", "last_login_ip")
