"""add object bans

Revision ID: 0018_object_bans
Revises: 0017_object_categories
Create Date: 2026-07-02
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0018_object_bans"
down_revision = "0017_object_categories"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(column["name"] == column_name for column in inspector.get_columns(table_name))


def upgrade() -> None:
    with op.batch_alter_table("objects") as batch_op:
        if not _column_exists("objects", "is_banned"):
            batch_op.add_column(sa.Column("is_banned", sa.Boolean(), nullable=False, server_default=sa.false()))
        if not _column_exists("objects", "ban_reason"):
            batch_op.add_column(sa.Column("ban_reason", sa.Text(), nullable=True))
        if not _column_exists("objects", "banned_at"):
            batch_op.add_column(sa.Column("banned_at", sa.DateTime(timezone=True), nullable=True))
        if not _column_exists("objects", "banned_by_user_id"):
            batch_op.add_column(sa.Column("banned_by_user_id", sa.Integer(), nullable=True))
    try:
        op.create_foreign_key(
            "fk_objects_banned_by_user_id_users",
            "objects",
            "users",
            ["banned_by_user_id"],
            ["id"],
        )
    except (NotImplementedError, sa.exc.OperationalError):
        pass


def downgrade() -> None:
    try:
        op.drop_constraint("fk_objects_banned_by_user_id_users", "objects", type_="foreignkey")
    except (NotImplementedError, sa.exc.OperationalError):
        pass
    with op.batch_alter_table("objects") as batch_op:
        if _column_exists("objects", "banned_by_user_id"):
            batch_op.drop_column("banned_by_user_id")
        if _column_exists("objects", "banned_at"):
            batch_op.drop_column("banned_at")
        if _column_exists("objects", "ban_reason"):
            batch_op.drop_column("ban_reason")
        if _column_exists("objects", "is_banned"):
            batch_op.drop_column("is_banned")
