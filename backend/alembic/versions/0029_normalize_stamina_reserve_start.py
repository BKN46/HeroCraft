"""normalize stamina reserve start time

Revision ID: 0029_normalize_stamina_reserve_start
Revises: 0028_stamina_reserve
Create Date: 2026-07-04
"""
from __future__ import annotations

from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa


revision = "0029_normalize_stamina_reserve_start"
down_revision = "0028_stamina_reserve"
branch_labels = None
depends_on = None


STAMINA_MAX = 30
STAMINA_RECOVERY_SECONDS = 3 * 60


def _as_utc(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def upgrade() -> None:
    bind = op.get_bind()
    current = datetime.now(timezone.utc)
    rows = bind.execute(sa.text("SELECT id, stamina, stamina_updated_at FROM users")).mappings().all()
    for row in rows:
        stamina = max(0, min(STAMINA_MAX, int(row["stamina"] or 0)))
        updated_at = _as_utc(row["stamina_updated_at"])
        if updated_at is not None and stamina < STAMINA_MAX:
            elapsed = int((current - updated_at).total_seconds())
            if elapsed > 0:
                stamina = min(STAMINA_MAX, stamina + elapsed // STAMINA_RECOVERY_SECONDS)
        bind.execute(
            sa.text("UPDATE users SET stamina = :stamina, stamina_updated_at = :updated_at WHERE id = :user_id"),
            {"stamina": stamina, "updated_at": current, "user_id": row["id"]},
        )


def downgrade() -> None:
    pass
