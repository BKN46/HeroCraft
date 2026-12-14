"""add per-provider model profiles and token pricing snapshots

Revision ID: 0043_llm_provider_profiles
Revises: 0042_llm_provider_settings
Create Date: 2026-08-27
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0043_llm_provider_profiles"
down_revision = "0042_llm_provider_settings"
branch_labels = None
depends_on = None


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def _column_exists(table_name: str, column_name: str) -> bool:
    if not _table_exists(table_name):
        return False
    return column_name in {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table_name)}


def upgrade() -> None:
    if not _table_exists("llm_provider_profiles"):
        op.create_table(
            "llm_provider_profiles",
            sa.Column("provider", sa.String(length=40), nullable=False),
            sa.Column("model", sa.String(length=120), nullable=False),
            sa.Column("request_parameters_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("diamonds_per_million_tokens", sa.Integer(), nullable=False, server_default="9000"),
            sa.Column("updated_by_user_id", sa.Integer(), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("provider"),
        )
    if not _column_exists("llm_token_usage_records", "diamonds_per_million_tokens"):
        op.add_column(
            "llm_token_usage_records",
            sa.Column("diamonds_per_million_tokens", sa.Integer(), nullable=False, server_default="9000"),
        )


def downgrade() -> None:
    if _column_exists("llm_token_usage_records", "diamonds_per_million_tokens"):
        op.drop_column("llm_token_usage_records", "diamonds_per_million_tokens")
    if _table_exists("llm_provider_profiles"):
        op.drop_table("llm_provider_profiles")
