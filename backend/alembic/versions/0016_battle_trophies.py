"""add battle trophies

Revision ID: 0016_battle_trophies
Revises: 0015_expand_object_emoji
Create Date: 2026-07-01
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0016_battle_trophies"
down_revision = "0015_expand_object_emoji"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(column["name"] == column_name for column in inspector.get_columns(table_name))


def upgrade() -> None:
    with op.batch_alter_table("battles") as batch_op:
        if not _column_exists("battles", "trophy_status"):
            batch_op.add_column(
                sa.Column(
                    "trophy_status",
                    sa.String(length=24),
                    nullable=False,
                    server_default="not_applicable",
                )
            )
        if not _column_exists("battles", "trophy_object_id"):
            batch_op.add_column(sa.Column("trophy_object_id", sa.Integer(), nullable=True))
        if not _column_exists("battles", "trophy_snapshot"):
            batch_op.add_column(sa.Column("trophy_snapshot", sa.Text(), nullable=True))
    try:
        op.create_foreign_key(
            "fk_battles_trophy_object_id_objects",
            "battles",
            "objects",
            ["trophy_object_id"],
            ["id"],
        )
    except (NotImplementedError, sa.exc.OperationalError):
        pass


def downgrade() -> None:
    try:
        op.drop_constraint("fk_battles_trophy_object_id_objects", "battles", type_="foreignkey")
    except (NotImplementedError, sa.exc.OperationalError):
        pass
    with op.batch_alter_table("battles") as batch_op:
        if _column_exists("battles", "trophy_snapshot"):
            batch_op.drop_column("trophy_snapshot")
        if _column_exists("battles", "trophy_object_id"):
            batch_op.drop_column("trophy_object_id")
        if _column_exists("battles", "trophy_status"):
            batch_op.drop_column("trophy_status")
