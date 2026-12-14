"""add runtime llm provider settings

Revision ID: 0042_llm_provider_settings
Revises: 0041_daily_and_permanent_stamina
Create Date: 2026-08-21
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0042_llm_provider_settings"
down_revision = "0041_daily_and_permanent_stamina"
branch_labels = None
depends_on = None


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if _table_exists("llm_provider_settings"):
        return
    op.create_table(
        "llm_provider_settings",
        sa.Column("key", sa.String(length=32), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False, server_default="deepseek"),
        sa.Column("updated_by_user_id", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("key"),
    )
def downgrade() -> None:
    if _table_exists("llm_provider_settings"):
        op.drop_table("llm_provider_settings")
