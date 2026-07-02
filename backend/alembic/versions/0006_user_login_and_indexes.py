"""add user last login and query indexes

Revision ID: 0006_user_login_and_indexes
Revises: 0005_battle_llm_audit
Create Date: 2026-06-30
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0006_user_login_and_indexes"
down_revision = "0005_battle_llm_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))

    op.create_index("ix_users_solo_elo_id", "users", ["solo_elo", "id"])
    op.create_index("ix_users_team_elo_id", "users", ["team_elo", "id"])
    op.create_index("ix_objects_type_name", "objects", ["type", "name"])
    op.create_index("ix_recipes_updated_id", "recipes", ["updated_at", "id"])
    op.create_index("ix_battles_attacker_created", "battles", ["attacker_id", "created_at"])
    op.create_index("ix_battles_defender_created", "battles", ["defender_id", "created_at"])
    op.create_index("ix_battles_mode_created", "battles", ["mode", "created_at"])
    op.create_index("ix_messages_user_created", "messages", ["user_id", "created_at"])
    op.create_index(
        "ix_season_standings_season_mode_rank",
        "season_standings",
        ["season_id", "mode", "rank"],
    )


def downgrade() -> None:
    op.drop_index("ix_season_standings_season_mode_rank", table_name="season_standings")
    op.drop_index("ix_messages_user_created", table_name="messages")
    op.drop_index("ix_battles_mode_created", table_name="battles")
    op.drop_index("ix_battles_defender_created", table_name="battles")
    op.drop_index("ix_battles_attacker_created", table_name="battles")
    op.drop_index("ix_recipes_updated_id", table_name="recipes")
    op.drop_index("ix_objects_type_name", table_name="objects")
    op.drop_index("ix_users_team_elo_id", table_name="users")
    op.drop_index("ix_users_solo_elo_id", table_name="users")
    op.drop_column("users", "last_login_at")
