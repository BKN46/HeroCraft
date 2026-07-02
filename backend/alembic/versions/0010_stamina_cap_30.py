"""raise stamina cap to 30

Revision ID: 0010_stamina_cap_30
Revises: 0009_stamina_and_diamonds
Create Date: 2026-06-30
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0010_stamina_cap_30"
down_revision = "0009_stamina_and_diamonds"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE users SET stamina = 30 WHERE stamina >= 20")
    op.execute("UPDATE users SET stamina = 0 WHERE stamina < 0")
    op.execute("UPDATE users SET stamina = 30 WHERE stamina > 30")
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "stamina",
            existing_type=sa.Integer(),
            existing_nullable=False,
            server_default="30",
        )


def downgrade() -> None:
    op.execute("UPDATE users SET stamina = 20 WHERE stamina > 20")
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "stamina",
            existing_type=sa.Integer(),
            existing_nullable=False,
            server_default="20",
        )
