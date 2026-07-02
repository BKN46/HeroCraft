"""add concept type and mythic background standards

Revision ID: 0008_concept_and_mythic_standards
Revises: 0007_creature_object_type
Create Date: 2026-06-30
"""
from __future__ import annotations

from alembic import op

revision = "0008_concept_and_mythic_standards"
down_revision = "0007_creature_object_type"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(128)")

    op.execute(
        """
        DELETE FROM objects
        WHERE type = 'character'
          AND EXISTS (
            SELECT 1
            FROM objects AS existing
            WHERE existing.name = objects.name
              AND existing.type = 'creature'
          )
        """
    )
    op.execute("UPDATE objects SET type = 'creature' WHERE type = 'character'")


def downgrade() -> None:
    pass
