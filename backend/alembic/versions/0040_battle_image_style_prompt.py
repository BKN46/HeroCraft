"""store battle image style prompts

Revision ID: 0040_battle_image_style_prompt
Revises: 0039_battle_image_generations
Create Date: 2026-07-19
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0040_battle_image_style_prompt"
down_revision = "0039_battle_image_generations"
branch_labels = None
depends_on = None


def _column_exists(table_name: str, column_name: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    if table_name not in inspector.get_table_names():
        return False
    return column_name in {column["name"] for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    if not _column_exists("battle_image_generations", "style_prompt"):
        op.add_column("battle_image_generations", sa.Column("style_prompt", sa.Text(), nullable=True))


def downgrade() -> None:
    if _column_exists("battle_image_generations", "style_prompt"):
        op.drop_column("battle_image_generations", "style_prompt")
