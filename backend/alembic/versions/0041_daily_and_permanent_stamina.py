"""add daily and permanent stamina balances

Revision ID: 0041_daily_and_permanent_stamina
Revises: 0040_battle_image_style_prompt
Create Date: 2026-08-20
"""
from __future__ import annotations

from datetime import date

from alembic import op
import sqlalchemy as sa


revision = "0041_daily_and_permanent_stamina"
down_revision = "0040_battle_image_style_prompt"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    if table_name not in inspector.get_table_names():
        return False
    return column_name in {column["name"] for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    if not _column_exists("users", "stamina_date"):
        op.add_column(
            "users",
            sa.Column("stamina_date", sa.Date(), nullable=False, server_default=date.today().isoformat()),
        )
    if not _column_exists("users", "permanent_stamina"):
        op.add_column(
            "users",
            sa.Column("permanent_stamina", sa.Integer(), nullable=False, server_default="0"),
        )
        if _column_exists("users", "stamina_reserve"):
            op.execute(
                sa.text(
                    "UPDATE users SET permanent_stamina = "
                    "CASE WHEN stamina_reserve > 0 THEN stamina_reserve ELSE 0 END"
                )
            )


def downgrade() -> None:
    if _column_exists("users", "permanent_stamina"):
        if _column_exists("users", "stamina_reserve"):
            op.execute(sa.text("UPDATE users SET stamina_reserve = permanent_stamina"))
        op.drop_column("users", "permanent_stamina")
    if _column_exists("users", "stamina_date"):
        op.drop_column("users", "stamina_date")
