"""add per-player battle image generations

Revision ID: 0039_battle_image_generations
Revises: 0038_custom_battle_scenes
Create Date: 2026-07-19
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0039_battle_image_generations"
down_revision = "0038_custom_battle_scenes"
branch_labels = None
depends_on = None


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if _table_exists("battle_image_generations"):
        return
    op.create_table(
        "battle_image_generations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("battle_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="failed"),
        sa.Column("request_token", sa.String(length=64), nullable=False),
        sa.Column("charge_reserved", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("cost_diamonds", sa.Integer(), nullable=False, server_default="500"),
        sa.Column("image_token", sa.String(length=80), nullable=True),
        sa.Column("image_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("prompt_text", sa.Text(), nullable=True),
        sa.Column("prompt_llm_raw_response", sa.Text(), nullable=True),
        sa.Column("provider", sa.String(length=40), nullable=False, server_default="volcengine_ark"),
        sa.Column("model", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("last_error", sa.String(length=240), nullable=True),
        sa.Column("pending_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["battle_id"], ["battles.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.UniqueConstraint("battle_id", "user_id", name="uq_battle_image_generation_battle_user"),
        sa.UniqueConstraint("request_token", name="uq_battle_image_generation_request_token"),
        sa.UniqueConstraint("image_token", name="uq_battle_image_generation_image_token"),
    )
    op.create_index("ix_battle_image_generations_battle_id", "battle_image_generations", ["battle_id"])
    op.create_index("ix_battle_image_generations_user_id", "battle_image_generations", ["user_id"])
    op.create_index("ix_battle_image_generations_status", "battle_image_generations", ["status"])
    op.create_index(
        "ix_battle_image_generations_status_updated",
        "battle_image_generations",
        ["status", "updated_at"],
    )


def downgrade() -> None:
    if _table_exists("battle_image_generations"):
        op.drop_table("battle_image_generations")
