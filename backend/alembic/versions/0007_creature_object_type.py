"""rename character object type to creature

Revision ID: 0007_creature_object_type
Revises: 0006_user_login_and_indexes
Create Date: 2026-06-30
"""
from __future__ import annotations

from alembic import op

revision = "0007_creature_object_type"
down_revision = "0006_user_login_and_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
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
    op.execute("UPDATE objects SET type = 'character' WHERE type = 'creature'")
