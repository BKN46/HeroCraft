"""add player object categories

Revision ID: 0017_object_categories
Revises: 0016_battle_trophies
Create Date: 2026-07-01
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0017_object_categories"
down_revision = "0016_battle_trophies"
branch_labels = None
depends_on = None


def _table_exists(table_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return table_name in inspector.get_table_names()


def upgrade() -> None:
    if not _table_exists("object_categories"):
        op.create_table(
            "object_categories",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=32), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "name", name="uq_object_category_user_name"),
        )
        op.create_index("ix_object_categories_user_id", "object_categories", ["user_id"])
        op.create_index("ix_object_categories_user_name", "object_categories", ["user_id", "name"])

    if not _table_exists("object_category_assignments"):
        op.create_table(
            "object_category_assignments",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("object_id", sa.Integer(), nullable=False),
            sa.Column("category_id", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["category_id"], ["object_categories.id"]),
            sa.ForeignKeyConstraint(["object_id"], ["objects.id"]),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "object_id", "category_id", name="uq_object_category_assignment"),
        )
        op.create_index("ix_object_category_assignments_user_id", "object_category_assignments", ["user_id"])
        op.create_index("ix_object_category_assignments_object_id", "object_category_assignments", ["object_id"])
        op.create_index("ix_object_category_assignments_category_id", "object_category_assignments", ["category_id"])
        op.create_index(
            "ix_object_category_assignments_user_object",
            "object_category_assignments",
            ["user_id", "object_id"],
        )
        op.create_index(
            "ix_object_category_assignments_user_category",
            "object_category_assignments",
            ["user_id", "category_id"],
        )


def downgrade() -> None:
    if _table_exists("object_category_assignments"):
        op.drop_index("ix_object_category_assignments_user_category", table_name="object_category_assignments")
        op.drop_index("ix_object_category_assignments_user_object", table_name="object_category_assignments")
        op.drop_index("ix_object_category_assignments_category_id", table_name="object_category_assignments")
        op.drop_index("ix_object_category_assignments_object_id", table_name="object_category_assignments")
        op.drop_index("ix_object_category_assignments_user_id", table_name="object_category_assignments")
        op.drop_table("object_category_assignments")
    if _table_exists("object_categories"):
        op.drop_index("ix_object_categories_user_name", table_name="object_categories")
        op.drop_index("ix_object_categories_user_id", table_name="object_categories")
        op.drop_table("object_categories")
