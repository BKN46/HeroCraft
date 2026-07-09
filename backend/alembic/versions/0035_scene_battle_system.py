"""add scene battle loadouts and leaderboards

Revision ID: 0035_scene_battle_system
Revises: 0034_friend_battle_diamond_billing
Create Date: 2026-07-08
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0035_scene_battle_system"
down_revision = "0034_friend_battle_diamond_billing"
branch_labels = None
depends_on = None


def _table_exists(table_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return table_name in inspector.get_table_names()


def _column_exists(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(column["name"] == column_name for column in inspector.get_columns(table_name))


def _index_exists(table_name: str, index_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(index["name"] == index_name for index in inspector.get_indexes(table_name))


def _unique_exists(table_name: str, constraint_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(item["name"] == constraint_name for item in inspector.get_unique_constraints(table_name))


def upgrade() -> None:
    if not _column_exists("loadouts", "scene_id"):
        op.add_column("loadouts", sa.Column("scene_id", sa.String(length=64), nullable=False, server_default="casual"))
    if not _column_exists("loadouts", "review_status"):
        op.add_column("loadouts", sa.Column("review_status", sa.String(length=24), nullable=False, server_default="not_required"))
    if not _column_exists("loadouts", "review_reason"):
        op.add_column("loadouts", sa.Column("review_reason", sa.Text(), nullable=True))
    if not _column_exists("loadouts", "review_raw_response"):
        op.add_column("loadouts", sa.Column("review_raw_response", sa.Text(), nullable=True))
    if not _column_exists("loadouts", "reviewed_at"):
        op.add_column("loadouts", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
    if _unique_exists("loadouts", "uq_loadout_user_mode"):
        with op.batch_alter_table("loadouts") as batch_op:
            batch_op.drop_constraint("uq_loadout_user_mode", type_="unique")
    if not _unique_exists("loadouts", "uq_loadout_user_scene_mode"):
        with op.batch_alter_table("loadouts") as batch_op:
            batch_op.create_unique_constraint("uq_loadout_user_scene_mode", ["user_id", "scene_id", "mode"])
    if not _index_exists("loadouts", "ix_loadouts_scene_id"):
        op.create_index("ix_loadouts_scene_id", "loadouts", ["scene_id"])
    if not _index_exists("loadouts", "ix_loadouts_scene_mode"):
        op.create_index("ix_loadouts_scene_mode", "loadouts", ["scene_id", "mode"])

    if not _column_exists("battles", "scene_id"):
        op.add_column("battles", sa.Column("scene_id", sa.String(length=64), nullable=False, server_default="casual"))
    if not _column_exists("battles", "scene_snapshot_json"):
        op.add_column("battles", sa.Column("scene_snapshot_json", sa.Text(), nullable=True))
    if not _column_exists("battles", "wish_points_awarded"):
        op.add_column("battles", sa.Column("wish_points_awarded", sa.Integer(), nullable=False, server_default="0"))
    if not _index_exists("battles", "ix_battles_scene_id"):
        op.create_index("ix_battles_scene_id", "battles", ["scene_id"])

    if not _table_exists("scene_leaderboard_caches"):
        op.create_table(
            "scene_leaderboard_caches",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("scene_id", sa.String(length=64), nullable=False),
            sa.Column("entries_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("scene_id", name="uq_scene_leaderboard_caches_scene_id"),
        )
        op.create_index("ix_scene_leaderboard_caches_scene_id", "scene_leaderboard_caches", ["scene_id"])


def downgrade() -> None:
    if _table_exists("scene_leaderboard_caches"):
        if _index_exists("scene_leaderboard_caches", "ix_scene_leaderboard_caches_scene_id"):
            op.drop_index("ix_scene_leaderboard_caches_scene_id", table_name="scene_leaderboard_caches")
        op.drop_table("scene_leaderboard_caches")

    if _index_exists("battles", "ix_battles_scene_id"):
        op.drop_index("ix_battles_scene_id", table_name="battles")
    for column_name in ("wish_points_awarded", "scene_snapshot_json", "scene_id"):
        if _column_exists("battles", column_name):
            op.drop_column("battles", column_name)

    if _index_exists("loadouts", "ix_loadouts_scene_mode"):
        op.drop_index("ix_loadouts_scene_mode", table_name="loadouts")
    if _index_exists("loadouts", "ix_loadouts_scene_id"):
        op.drop_index("ix_loadouts_scene_id", table_name="loadouts")
    if _unique_exists("loadouts", "uq_loadout_user_scene_mode"):
        with op.batch_alter_table("loadouts") as batch_op:
            batch_op.drop_constraint("uq_loadout_user_scene_mode", type_="unique")
    if not _unique_exists("loadouts", "uq_loadout_user_mode"):
        with op.batch_alter_table("loadouts") as batch_op:
            batch_op.create_unique_constraint("uq_loadout_user_mode", ["user_id", "mode"])
    for column_name in ("reviewed_at", "review_raw_response", "review_reason", "review_status", "scene_id"):
        if _column_exists("loadouts", column_name):
            op.drop_column("loadouts", column_name)
