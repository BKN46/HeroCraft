"""allow system admin audit rows

Revision ID: 0021_nullable_admin_audit_user
Revises: 0020_plaza_craft_purchases
Create Date: 2026-07-02
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0021_nullable_admin_audit_user"
down_revision = "0020_plaza_craft_purchases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("admin_audits") as batch_op:
        batch_op.alter_column(
            "admin_user_id",
            existing_type=sa.Integer(),
            nullable=True,
        )


def downgrade() -> None:
    with op.batch_alter_table("admin_audits") as batch_op:
        batch_op.alter_column(
            "admin_user_id",
            existing_type=sa.Integer(),
            nullable=False,
        )
