"""add recipe operations

Revision ID: 0011_recipe_operations
Revises: 0010_stamina_cap_30
Create Date: 2026-07-01
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0011_recipe_operations"
down_revision = "0010_stamina_cap_30"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("recipes") as batch_op:
        batch_op.add_column(sa.Column("operation", sa.String(length=16), nullable=False, server_default="add"))
        batch_op.drop_constraint("uq_recipe_pair", type_="unique")
        batch_op.create_unique_constraint(
            "uq_recipe_operation_pair",
            ["operation", "ingredient_a_id", "ingredient_b_id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("recipes") as batch_op:
        batch_op.drop_constraint("uq_recipe_operation_pair", type_="unique")
        batch_op.create_unique_constraint("uq_recipe_pair", ["ingredient_a_id", "ingredient_b_id"])
        batch_op.drop_column("operation")
