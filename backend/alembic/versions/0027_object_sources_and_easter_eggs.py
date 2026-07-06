"""add object source metadata

Revision ID: 0027_object_sources_and_easter_eggs
Revises: 0026_battle_draws_and_rematch_cooldown
Create Date: 2026-07-04
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0027_object_sources_and_easter_eggs"
down_revision = "0026_battle_draws_and_rematch_cooldown"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(column["name"] == column_name for column in inspector.get_columns(table_name))


def _index_exists(table_name: str, index_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(index["name"] == index_name for index in inspector.get_indexes(table_name))


def upgrade() -> None:
    if not _column_exists("objects", "source"):
        op.add_column("objects", sa.Column("source", sa.String(length=24), nullable=False, server_default="llm"))
    if not _column_exists("objects", "source_key"):
        op.add_column("objects", sa.Column("source_key", sa.String(length=120), nullable=True))
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            update objects
            set source = 'system'
            where type = 'element' and name in ('水', '火', '土', '风')
            """
        )
    )
    if not _index_exists("objects", "ix_objects_source"):
        op.create_index("ix_objects_source", "objects", ["source"])
    if not _index_exists("objects", "ix_objects_source_key_unique"):
        op.create_index("ix_objects_source_key_unique", "objects", ["source_key"], unique=True)


def downgrade() -> None:
    if _index_exists("objects", "ix_objects_source_key_unique"):
        op.drop_index("ix_objects_source_key_unique", table_name="objects")
    if _index_exists("objects", "ix_objects_source"):
        op.drop_index("ix_objects_source", table_name="objects")
    if _column_exists("objects", "source_key"):
        op.drop_column("objects", "source_key")
    if _column_exists("objects", "source"):
        op.drop_column("objects", "source")
