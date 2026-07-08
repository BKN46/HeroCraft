"""add friend battle diamond billing fields

Revision ID: 0034_friend_battle_diamond_billing
Revises: 0033_llm_token_usage_records
Create Date: 2026-07-07
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0034_friend_battle_diamond_billing"
down_revision = "0033_llm_token_usage_records"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(column["name"] == column_name for column in inspector.get_columns(table_name))


def upgrade() -> None:
    if not _column_exists("battles", "payment_method"):
        op.add_column("battles", sa.Column("payment_method", sa.String(length=16), nullable=False, server_default="chance"))
    if not _column_exists("battles", "diamond_cost"):
        op.add_column("battles", sa.Column("diamond_cost", sa.Integer(), nullable=False, server_default="0"))
    if not _column_exists("battles", "llm_total_tokens"):
        op.add_column("battles", sa.Column("llm_total_tokens", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    if _column_exists("battles", "llm_total_tokens"):
        op.drop_column("battles", "llm_total_tokens")
    if _column_exists("battles", "diamond_cost"):
        op.drop_column("battles", "diamond_cost")
    if _column_exists("battles", "payment_method"):
        op.drop_column("battles", "payment_method")
