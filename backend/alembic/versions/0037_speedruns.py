"""add speedrun records and main challenge setting

Revision ID: 0037_speedruns
Revises: 0036_bounties
Create Date: 2026-07-08
"""
from __future__ import annotations

from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa


revision = "0037_speedruns"
down_revision = "0036_bounties"
branch_labels = None
depends_on = None

DEFAULT_MAIN_CHALLENGE_OBJECT_ID = 96449


def _table_exists(table_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return table_name in inspector.get_table_names()


def _index_exists(table_name: str, index_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(index["name"] == index_name for index in inspector.get_indexes(table_name))


def upgrade() -> None:
    if not _table_exists("speedrun_records"):
        op.create_table(
            "speedrun_records",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("user_nickname", sa.String(length=40), nullable=False),
            sa.Column("result_object_id", sa.Integer(), nullable=False),
            sa.Column("result_snapshot_json", sa.Text(), nullable=False),
            sa.Column("step_count", sa.Integer(), nullable=False),
            sa.Column("challenge_count", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("steps_json", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.ForeignKeyConstraint(["result_object_id"], ["objects.id"]),
            sa.UniqueConstraint("user_id", "result_object_id", name="uq_speedrun_user_result"),
        )
        op.create_index("ix_speedrun_records_user_id", "speedrun_records", ["user_id"])
        op.create_index("ix_speedrun_records_result_object_id", "speedrun_records", ["result_object_id"])
        op.create_index(
            "ix_speedrun_records_result_rank",
            "speedrun_records",
            ["result_object_id", "step_count", "updated_at", "id"],
        )

    if not _table_exists("speedrun_challenge_settings"):
        op.create_table(
            "speedrun_challenge_settings",
            sa.Column("key", sa.String(length=32), primary_key=True),
            sa.Column("object_id", sa.Integer(), nullable=True),
            sa.Column("updated_by_user_id", sa.Integer(), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.id"]),
        )
        op.bulk_insert(
            sa.table(
                "speedrun_challenge_settings",
                sa.column("key", sa.String),
                sa.column("object_id", sa.Integer),
                sa.column("updated_at", sa.DateTime(timezone=True)),
            ),
            [
                {
                    "key": "main",
                    "object_id": DEFAULT_MAIN_CHALLENGE_OBJECT_ID,
                    "updated_at": datetime.now(timezone.utc),
                }
            ],
        )


def downgrade() -> None:
    if _table_exists("speedrun_challenge_settings"):
        op.drop_table("speedrun_challenge_settings")
    if _table_exists("speedrun_records"):
        for index_name in (
            "ix_speedrun_records_result_rank",
            "ix_speedrun_records_result_object_id",
            "ix_speedrun_records_user_id",
        ):
            if _index_exists("speedrun_records", index_name):
                op.drop_index(index_name, table_name="speedrun_records")
        op.drop_table("speedrun_records")
