"""add llm token usage records

Revision ID: 0033_llm_token_usage_records
Revises: 0032_wish_points
Create Date: 2026-07-07
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0033_llm_token_usage_records"
down_revision = "0032_wish_points"
branch_labels = None
depends_on = None


def _table_exists(table_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return table_name in inspector.get_table_names()


def upgrade() -> None:
    if _table_exists("llm_token_usage_records"):
        return
    op.create_table(
        "llm_token_usage_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("source", sa.String(length=24), nullable=False, server_default="system"),
        sa.Column("feature", sa.String(length=80), nullable=False),
        sa.Column("operation", sa.String(length=80), nullable=True),
        sa.Column("provider", sa.String(length=40), nullable=False, server_default="deepseek"),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("is_mock", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("raw_usage_json", sa.Text(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("error_type", sa.String(length=80), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("context_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_llm_token_usage_created", "llm_token_usage_records", ["created_at"])
    op.create_index("ix_llm_token_usage_user_created", "llm_token_usage_records", ["user_id", "created_at"])
    op.create_index("ix_llm_token_usage_feature_created", "llm_token_usage_records", ["feature", "created_at"])
    op.create_index("ix_llm_token_usage_request_id", "llm_token_usage_records", ["request_id"])
    op.create_index("ix_llm_token_usage_model_created", "llm_token_usage_records", ["model", "created_at"])


def downgrade() -> None:
    if _table_exists("llm_token_usage_records"):
        op.drop_table("llm_token_usage_records")
