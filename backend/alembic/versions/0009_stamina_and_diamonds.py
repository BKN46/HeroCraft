"""add stamina and diamond economy

Revision ID: 0009_stamina_and_diamonds
Revises: 0008_concept_and_mythic_standards
Create Date: 2026-06-30
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0009_stamina_and_diamonds"
down_revision = "0008_concept_and_mythic_standards"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    bind = op.get_bind()
    return any(existing["name"] == column for existing in inspect(bind).get_columns(table))


def upgrade() -> None:
    if not _has_column("users", "stamina"):
        op.add_column("users", sa.Column("stamina", sa.Integer(), nullable=False, server_default="30"))
    if not _has_column("users", "stamina_updated_at"):
        op.add_column(
            "users",
            sa.Column(
                "stamina_updated_at",
                sa.DateTime(timezone=True),
                nullable=True,
            ),
        )
    if not _has_column("users", "diamonds"):
        op.add_column("users", sa.Column("diamonds", sa.Integer(), nullable=False, server_default="0"))
    if not _has_column("redemption_codes", "reward_diamonds"):
        op.add_column("redemption_codes", sa.Column("reward_diamonds", sa.Integer(), nullable=False, server_default="1000"))
    if not _has_column("redemption_code_batches", "reward_diamonds"):
        op.add_column(
            "redemption_code_batches",
            sa.Column("reward_diamonds", sa.Integer(), nullable=False, server_default="1000"),
        )
    op.execute("UPDATE users SET stamina = 30, diamonds = 0, stamina_updated_at = CURRENT_TIMESTAMP")
    op.execute("UPDATE redemption_codes SET reward_diamonds = reward_chances * 1000")
    op.execute("UPDATE redemption_code_batches SET reward_diamonds = reward_chances * 1000")
    if _has_column("users", "stamina_updated_at"):
        with op.batch_alter_table("users") as batch_op:
            batch_op.alter_column(
                "stamina_updated_at",
                existing_type=sa.DateTime(timezone=True),
                nullable=False,
            )


def downgrade() -> None:
    op.drop_column("redemption_code_batches", "reward_diamonds")
    op.drop_column("redemption_codes", "reward_diamonds")
    op.drop_column("users", "diamonds")
    op.drop_column("users", "stamina_updated_at")
    op.drop_column("users", "stamina")
