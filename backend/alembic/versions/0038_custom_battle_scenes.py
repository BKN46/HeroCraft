"""add player custom battle scenes

Revision ID: 0038_custom_battle_scenes
Revises: 0037_speedruns
Create Date: 2026-07-10
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0038_custom_battle_scenes"
down_revision = "0037_speedruns"
branch_labels = None
depends_on = None


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def _index_exists(table_name: str, index_name: str) -> bool:
    return any(index["name"] == index_name for index in sa.inspect(op.get_bind()).get_indexes(table_name))


def upgrade() -> None:
    if not _table_exists("custom_battle_scenes"):
        op.create_table(
            "custom_battle_scenes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("creator_user_id", sa.Integer(), nullable=False),
            sa.Column("icon", sa.String(length=64), nullable=False),
            sa.Column("title", sa.String(length=60), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("battle_background", sa.String(length=20), nullable=False),
            sa.Column("review_rules_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
            sa.Column("creation_cost_diamonds", sa.Integer(), nullable=False, server_default="5000"),
            sa.Column("review_reason", sa.Text(), nullable=True),
            sa.Column("review_raw_response", sa.Text(), nullable=True),
            sa.Column("ranking_started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_published_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("admin_disabled_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("admin_disabled_by_user_id", sa.Integer(), nullable=True),
            sa.Column("admin_disabled_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["creator_user_id"], ["users.id"]),
            sa.ForeignKeyConstraint(["admin_disabled_by_user_id"], ["users.id"]),
        )
        op.create_index("ix_custom_battle_scenes_creator_user_id", "custom_battle_scenes", ["creator_user_id"])
        op.create_index("ix_custom_battle_scenes_status", "custom_battle_scenes", ["status"])
        op.create_index(
            "ix_custom_battle_scenes_creator_status",
            "custom_battle_scenes",
            ["creator_user_id", "status"],
        )
        op.create_index(
            "ix_custom_battle_scenes_status_created",
            "custom_battle_scenes",
            ["status", "created_at"],
        )
    if not _index_exists("battles", "ix_battles_scene_created"):
        op.create_index("ix_battles_scene_created", "battles", ["scene_id", "created_at"])


def downgrade() -> None:
    if _index_exists("battles", "ix_battles_scene_created"):
        op.drop_index("ix_battles_scene_created", table_name="battles")
    if _table_exists("custom_battle_scenes"):
        for index_name in (
            "ix_custom_battle_scenes_status_created",
            "ix_custom_battle_scenes_creator_status",
            "ix_custom_battle_scenes_status",
            "ix_custom_battle_scenes_creator_user_id",
        ):
            if _index_exists("custom_battle_scenes", index_name):
                op.drop_index(index_name, table_name="custom_battle_scenes")
        op.drop_table("custom_battle_scenes")
