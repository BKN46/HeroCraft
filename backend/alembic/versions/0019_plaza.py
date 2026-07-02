"""add plaza displays

Revision ID: 0019_plaza
Revises: 0018_object_bans
Create Date: 2026-07-02
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0019_plaza"
down_revision = "0018_object_bans"
branch_labels = None
depends_on = None


def _table_exists(table_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return table_name in inspector.get_table_names()


def upgrade() -> None:
    if not _table_exists("plaza_displays"):
        op.create_table(
            "plaza_displays",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("object_id", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["object_id"], ["objects.id"]),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", name="uq_plaza_display_user"),
        )
        op.create_index("ix_plaza_displays_user_id", "plaza_displays", ["user_id"])
        op.create_index("ix_plaza_displays_object_id", "plaza_displays", ["object_id"])
        op.create_index("ix_plaza_displays_object_updated", "plaza_displays", ["object_id", "updated_at"])

    if not _table_exists("plaza_craft_uses"):
        op.create_table(
            "plaza_craft_uses",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("display_user_id", sa.Integer(), nullable=False),
            sa.Column("display_object_id", sa.Integer(), nullable=False),
            sa.Column("plaza_display_id", sa.Integer(), nullable=True),
            sa.Column("operation", sa.String(length=16), nullable=False),
            sa.Column("result_status", sa.String(length=16), nullable=False),
            sa.Column("result_object_id", sa.Integer(), nullable=True),
            sa.Column("usage_date", sa.Date(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["display_object_id"], ["objects.id"]),
            sa.ForeignKeyConstraint(["display_user_id"], ["users.id"]),
            sa.ForeignKeyConstraint(["plaza_display_id"], ["plaza_displays.id"]),
            sa.ForeignKeyConstraint(["result_object_id"], ["objects.id"]),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_plaza_craft_uses_user_id", "plaza_craft_uses", ["user_id"])
        op.create_index("ix_plaza_craft_uses_display_user_id", "plaza_craft_uses", ["display_user_id"])
        op.create_index("ix_plaza_craft_uses_display_object_id", "plaza_craft_uses", ["display_object_id"])
        op.create_index("ix_plaza_craft_uses_usage_date", "plaza_craft_uses", ["usage_date"])
        op.create_index("ix_plaza_craft_uses_user_date", "plaza_craft_uses", ["user_id", "usage_date"])
        op.create_index(
            "ix_plaza_craft_uses_hotness",
            "plaza_craft_uses",
            ["display_user_id", "display_object_id", "created_at"],
        )


def downgrade() -> None:
    if _table_exists("plaza_craft_uses"):
        op.drop_index("ix_plaza_craft_uses_hotness", table_name="plaza_craft_uses")
        op.drop_index("ix_plaza_craft_uses_user_date", table_name="plaza_craft_uses")
        op.drop_index("ix_plaza_craft_uses_usage_date", table_name="plaza_craft_uses")
        op.drop_index("ix_plaza_craft_uses_display_object_id", table_name="plaza_craft_uses")
        op.drop_index("ix_plaza_craft_uses_display_user_id", table_name="plaza_craft_uses")
        op.drop_index("ix_plaza_craft_uses_user_id", table_name="plaza_craft_uses")
        op.drop_table("plaza_craft_uses")
    if _table_exists("plaza_displays"):
        op.drop_index("ix_plaza_displays_object_updated", table_name="plaza_displays")
        op.drop_index("ix_plaza_displays_object_id", table_name="plaza_displays")
        op.drop_index("ix_plaza_displays_user_id", table_name="plaza_displays")
        op.drop_table("plaza_displays")
