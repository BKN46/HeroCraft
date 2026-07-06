"""allow battle draws

Revision ID: 0026_battle_draws_and_rematch_cooldown
Revises: 0025_battle_balance_adjustments
Create Date: 2026-07-03
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0026_battle_draws_and_rematch_cooldown"
down_revision = "0025_battle_balance_adjustments"
branch_labels = None
depends_on = None


def _column_nullable(table_name: str, column_name: str) -> bool | None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for column in inspector.get_columns(table_name):
        if column["name"] == column_name:
            return bool(column.get("nullable"))
    return None


def upgrade() -> None:
    if _column_nullable("battles", "winner_user_id") is False:
        with op.batch_alter_table("battles") as batch_op:
            batch_op.alter_column(
                "winner_user_id",
                existing_type=sa.Integer(),
                nullable=True,
                existing_nullable=False,
            )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            update battles
            set winner_user_id = attacker_id
            where winner_user_id is null
            """
        )
    )
    if _column_nullable("battles", "winner_user_id") is True:
        with op.batch_alter_table("battles") as batch_op:
            batch_op.alter_column(
                "winner_user_id",
                existing_type=sa.Integer(),
                nullable=False,
                existing_nullable=True,
            )
