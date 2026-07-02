"""add plaza craft purchases

Revision ID: 0020_plaza_craft_purchases
Revises: 0019_plaza
Create Date: 2026-07-02
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0020_plaza_craft_purchases"
down_revision = "0019_plaza"
branch_labels = None
depends_on = None


def _table_exists(table_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return table_name in inspector.get_table_names()


def upgrade() -> None:
    if not _table_exists("plaza_craft_purchases"):
        op.create_table(
            "plaza_craft_purchases",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("purchase_date", sa.Date(), nullable=False),
            sa.Column("amount", sa.Integer(), nullable=False),
            sa.Column("cost_diamonds", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_plaza_craft_purchases_user_id", "plaza_craft_purchases", ["user_id"])
        op.create_index("ix_plaza_craft_purchases_purchase_date", "plaza_craft_purchases", ["purchase_date"])
        op.create_index(
            "ix_plaza_craft_purchases_user_date",
            "plaza_craft_purchases",
            ["user_id", "purchase_date"],
        )


def downgrade() -> None:
    if _table_exists("plaza_craft_purchases"):
        op.drop_index("ix_plaza_craft_purchases_user_date", table_name="plaza_craft_purchases")
        op.drop_index("ix_plaza_craft_purchases_purchase_date", table_name="plaza_craft_purchases")
        op.drop_index("ix_plaza_craft_purchases_user_id", table_name="plaza_craft_purchases")
        op.drop_table("plaza_craft_purchases")
