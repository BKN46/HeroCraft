"""initial HeroCraft schema

Revision ID: 0001_initial
Revises:
Create Date: 2026-06-30
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("login", sa.String(length=80), nullable=False),
        sa.Column("nickname", sa.String(length=40), nullable=False),
        sa.Column("password_hash", sa.String(length=256), nullable=False),
        sa.Column("is_admin", sa.Boolean(), nullable=False),
        sa.Column("solo_elo", sa.Integer(), nullable=False),
        sa.Column("team_elo", sa.Integer(), nullable=False),
        sa.Column("battle_chances", sa.Integer(), nullable=False),
        sa.Column("battle_chances_date", sa.Date(), nullable=False),
        sa.Column("sync_count", sa.Integer(), nullable=False),
        sa.Column("sync_count_date", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("login"),
        sa.UniqueConstraint("nickname"),
    )
    op.create_index("ix_users_login", "users", ["login"])
    op.create_index("ix_users_nickname", "users", ["nickname"])

    op.create_table(
        "objects",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("emoji", sa.String(length=16), nullable=False),
        sa.Column("type", sa.String(length=24), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("character_summary", sa.String(length=80), nullable=True),
        sa.Column("background", sa.String(length=20), nullable=True),
        sa.Column("specialty", sa.String(length=120), nullable=True),
        sa.Column("weakness", sa.String(length=120), nullable=True),
        sa.Column("first_discoverer_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("first_discoverer_nickname", sa.String(length=40), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("name", "type", name="uq_object_name_type"),
    )
    op.create_index("ix_objects_name", "objects", ["name"])
    op.create_index("ix_objects_type", "objects", ["type"])

    op.create_table(
        "recipes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ingredient_a_id", sa.Integer(), sa.ForeignKey("objects.id"), nullable=False),
        sa.Column("ingredient_b_id", sa.Integer(), sa.ForeignKey("objects.id"), nullable=False),
        sa.Column("result_object_id", sa.Integer(), sa.ForeignKey("objects.id"), nullable=True),
        sa.Column("failed", sa.Boolean(), nullable=False),
        sa.Column("failure_reason", sa.String(length=240), nullable=True),
        sa.Column("llm_raw_response", sa.Text(), nullable=True),
        sa.Column("llm_latency_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("ingredient_a_id", "ingredient_b_id", name="uq_recipe_pair"),
    )
    op.create_index("ix_recipes_ingredient_a_id", "recipes", ["ingredient_a_id"])
    op.create_index("ix_recipes_ingredient_b_id", "recipes", ["ingredient_b_id"])

    op.create_table(
        "player_discoveries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("object_id", sa.Integer(), sa.ForeignKey("objects.id"), nullable=False),
        sa.Column("method", sa.String(length=24), nullable=False),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "object_id", name="uq_player_object"),
    )
    op.create_index("ix_player_discoveries_user_id", "player_discoveries", ["user_id"])
    op.create_index("ix_player_discoveries_object_id", "player_discoveries", ["object_id"])

    op.create_table(
        "player_bitmaps",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("bits", sa.LargeBinary(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "loadouts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("mode", sa.String(length=12), nullable=False),
        sa.Column("data_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "mode", name="uq_loadout_user_mode"),
    )
    op.create_index("ix_loadouts_user_id", "loadouts", ["user_id"])
    op.create_index("ix_loadouts_mode", "loadouts", ["mode"])

    op.create_table(
        "battles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("attacker_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("defender_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("mode", sa.String(length=12), nullable=False),
        sa.Column("battle_type", sa.String(length=16), nullable=False),
        sa.Column("attacker_snapshot", sa.Text(), nullable=False),
        sa.Column("defender_snapshot", sa.Text(), nullable=False),
        sa.Column("environment", sa.String(length=80), nullable=False),
        sa.Column("weather", sa.String(length=80), nullable=False),
        sa.Column("winner_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("summary", sa.String(length=420), nullable=False),
        sa.Column("attacker_elo_before", sa.Integer(), nullable=True),
        sa.Column("attacker_elo_after", sa.Integer(), nullable=True),
        sa.Column("defender_elo_before", sa.Integer(), nullable=True),
        sa.Column("defender_elo_after", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_battles_attacker_id", "battles", ["attacker_id"])
    op.create_index("ix_battles_defender_id", "battles", ["defender_id"])
    op.create_index("ix_battles_mode", "battles", ["mode"])
    op.create_index("ix_battles_battle_type", "battles", ["battle_type"])
    op.create_index("ix_battles_winner_user_id", "battles", ["winner_user_id"])

    op.create_table(
        "friend_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("from_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("to_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_friend_requests_from_user_id", "friend_requests", ["from_user_id"])
    op.create_index("ix_friend_requests_to_user_id", "friend_requests", ["to_user_id"])

    op.create_table(
        "friendships",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_a_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("user_b_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_a_id", "user_b_id", name="uq_friend_pair"),
    )
    op.create_index("ix_friendships_user_a_id", "friendships", ["user_a_id"])
    op.create_index("ix_friendships_user_b_id", "friendships", ["user_b_id"])

    op.create_table(
        "messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("related_battle_id", sa.Integer(), sa.ForeignKey("battles.id"), nullable=True),
        sa.Column("read", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_messages_user_id", "messages", ["user_id"])
    op.create_index("ix_messages_kind", "messages", ["kind"])

    op.create_table(
        "redemption_codes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("batch", sa.String(length=80), nullable=False),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column("reward_chances", sa.Integer(), nullable=False),
        sa.Column("redeemed_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("redeemed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("disabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("code"),
    )
    op.create_index("ix_redemption_codes_batch", "redemption_codes", ["batch"])
    op.create_index("ix_redemption_codes_code", "redemption_codes", ["code"])

    op.create_table(
        "admin_audits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("admin_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("target", sa.String(length=120), nullable=False),
        sa.Column("detail_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_admin_audits_admin_user_id", "admin_audits", ["admin_user_id"])
    op.create_index("ix_admin_audits_action", "admin_audits", ["action"])


def downgrade() -> None:
    op.drop_table("admin_audits")
    op.drop_table("redemption_codes")
    op.drop_table("messages")
    op.drop_table("friendships")
    op.drop_table("friend_requests")
    op.drop_table("battles")
    op.drop_table("loadouts")
    op.drop_table("player_bitmaps")
    op.drop_table("player_discoveries")
    op.drop_table("recipes")
    op.drop_table("objects")
    op.drop_table("users")

