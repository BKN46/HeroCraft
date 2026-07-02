"""add daily contests

Revision ID: 0014_daily_contests
Revises: 0013_background_elo_leaderboards
Create Date: 2026-07-01
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0014_daily_contests"
down_revision = "0013_background_elo_leaderboards"
branch_labels = None
depends_on = None


def _table_exists(table_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return table_name in inspector.get_table_names()


def _index_exists(table_name: str, index_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(index["name"] == index_name for index in inspector.get_indexes(table_name))


def _create_index_if_missing(index_name: str, table_name: str, columns: list[str]) -> None:
    if not _index_exists(table_name, index_name):
        op.create_index(index_name, table_name, columns)


def upgrade() -> None:
    if not _table_exists("daily_contests"):
        op.create_table(
            "daily_contests",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("contest_date", sa.Date(), nullable=False),
            sa.Column("title", sa.String(length=120), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("judging_goal", sa.String(length=240), nullable=False),
            sa.Column("constraints_json", sa.Text(), nullable=False),
            sa.Column("llm_raw_response", sa.Text(), nullable=True),
            sa.Column("llm_latency_ms", sa.Integer(), nullable=True),
            sa.Column("leaderboard_version", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("reward_status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("reward_payload_json", sa.Text(), nullable=True),
            sa.Column("reward_granted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("contest_date", name="uq_daily_contest_date"),
        )
    _create_index_if_missing("ix_daily_contests_date", "daily_contests", ["contest_date"])
    if _index_exists("daily_contests", "ix_daily_contests_contest_date"):
        op.drop_index("ix_daily_contests_contest_date", table_name="daily_contests")

    if not _table_exists("daily_contest_submissions"):
        op.create_table(
            "daily_contest_submissions",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("contest_id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("user_nickname", sa.String(length=40), nullable=False),
            sa.Column("object_id", sa.Integer(), nullable=False),
            sa.Column("object_snapshot_json", sa.Text(), nullable=False),
            sa.Column("eligible", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("entered_leaderboard", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("final_rank", sa.Integer(), nullable=True),
            sa.Column("judge_comment", sa.Text(), nullable=False),
            sa.Column("comparison_json", sa.Text(), nullable=False),
            sa.Column("leaderboard_version", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("llm_raw_response", sa.Text(), nullable=True),
            sa.Column("llm_latency_ms", sa.Integer(), nullable=True),
            sa.Column("reward_status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("reward_payload_json", sa.Text(), nullable=True),
            sa.Column("reward_granted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["contest_id"], ["daily_contests.id"]),
            sa.ForeignKeyConstraint(["object_id"], ["objects.id"]),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing(
        "ix_daily_contest_submissions_contest_rank",
        "daily_contest_submissions",
        ["contest_id", "entered_leaderboard", "final_rank"],
    )
    _create_index_if_missing(
        "ix_daily_contest_submissions_user_contest",
        "daily_contest_submissions",
        ["user_id", "contest_id"],
    )
    _create_index_if_missing(op.f("ix_daily_contest_submissions_contest_id"), "daily_contest_submissions", ["contest_id"])
    _create_index_if_missing(op.f("ix_daily_contest_submissions_object_id"), "daily_contest_submissions", ["object_id"])
    _create_index_if_missing(op.f("ix_daily_contest_submissions_user_id"), "daily_contest_submissions", ["user_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_daily_contest_submissions_user_id"), table_name="daily_contest_submissions")
    op.drop_index(op.f("ix_daily_contest_submissions_object_id"), table_name="daily_contest_submissions")
    op.drop_index(op.f("ix_daily_contest_submissions_contest_id"), table_name="daily_contest_submissions")
    op.drop_index("ix_daily_contest_submissions_user_contest", table_name="daily_contest_submissions")
    op.drop_index("ix_daily_contest_submissions_contest_rank", table_name="daily_contest_submissions")
    op.drop_table("daily_contest_submissions")
    op.drop_index("ix_daily_contests_date", table_name="daily_contests")
    op.drop_table("daily_contests")
