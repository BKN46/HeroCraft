"""add seasons and leaderboard cache

Revision ID: 0002_seasons_leaderboards
Revises: 0001_initial
Create Date: 2026-06-30
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_seasons_leaderboards"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "seasons",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("month"),
    )
    op.create_index("ix_seasons_month", "seasons", ["month"])
    op.create_index("ix_seasons_status", "seasons", ["status"])

    op.create_table(
        "season_standings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("season_id", sa.Integer(), sa.ForeignKey("seasons.id"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("mode", sa.String(length=12), nullable=False),
        sa.Column("final_elo", sa.Integer(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("season_id", "user_id", "mode", name="uq_season_user_mode"),
    )
    op.create_index("ix_season_standings_season_id", "season_standings", ["season_id"])
    op.create_index("ix_season_standings_user_id", "season_standings", ["user_id"])
    op.create_index("ix_season_standings_mode", "season_standings", ["mode"])

    op.create_table(
        "leaderboard_caches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("season_id", sa.Integer(), sa.ForeignKey("seasons.id"), nullable=False),
        sa.Column("mode", sa.String(length=12), nullable=False),
        sa.Column("entries_json", sa.Text(), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("season_id", "mode", name="uq_leaderboard_season_mode"),
    )
    op.create_index("ix_leaderboard_caches_season_id", "leaderboard_caches", ["season_id"])
    op.create_index("ix_leaderboard_caches_mode", "leaderboard_caches", ["mode"])


def downgrade() -> None:
    op.drop_table("leaderboard_caches")
    op.drop_table("season_standings")
    op.drop_table("seasons")

