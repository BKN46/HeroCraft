"""split elo and leaderboards by background

Revision ID: 0013_background_elo_leaderboards
Revises: 0012_battle_summary_500
Create Date: 2026-07-01
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0013_background_elo_leaderboards"
down_revision = "0012_battle_summary_500"
branch_labels = None
depends_on = None


USER_ELO_COLUMNS = (
    "solo_reality_elo",
    "solo_history_elo",
    "solo_fantasy_elo",
    "team_reality_elo",
    "team_history_elo",
    "team_fantasy_elo",
)


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        for column_name in USER_ELO_COLUMNS:
            batch_op.add_column(sa.Column(column_name, sa.Integer(), nullable=False, server_default="1000"))

    for column_name in USER_ELO_COLUMNS:
        op.create_index(f"ix_users_{column_name}_id", "users", [column_name, "id"])

    with op.batch_alter_table("battles") as batch_op:
        batch_op.add_column(sa.Column("background_pool", sa.String(length=20), nullable=True))
    op.create_index("ix_battles_background_pool", "battles", ["background_pool"])

    with op.batch_alter_table("leaderboard_caches") as batch_op:
        batch_op.add_column(sa.Column("background_pool", sa.String(length=20), nullable=False, server_default="现实"))
        batch_op.drop_constraint("uq_leaderboard_season_mode", type_="unique")
        batch_op.create_unique_constraint(
            "uq_leaderboard_season_mode_background",
            ["season_id", "mode", "background_pool"],
        )
    op.create_index("ix_leaderboard_caches_background_pool", "leaderboard_caches", ["background_pool"])

    with op.batch_alter_table("season_standings") as batch_op:
        batch_op.add_column(sa.Column("background_pool", sa.String(length=20), nullable=False, server_default="现实"))
        batch_op.drop_constraint("uq_season_user_mode", type_="unique")
        batch_op.drop_index("ix_season_standings_season_mode_rank")
        batch_op.create_unique_constraint(
            "uq_season_user_mode_background",
            ["season_id", "user_id", "mode", "background_pool"],
        )
        batch_op.create_index(
            "ix_season_standings_season_mode_background_rank",
            ["season_id", "mode", "background_pool", "rank"],
        )
    op.create_index("ix_season_standings_background_pool", "season_standings", ["background_pool"])

    elo_assignments = ", ".join(["solo_elo = 1000", "team_elo = 1000", *[f"{name} = 1000" for name in USER_ELO_COLUMNS]])
    op.execute(f"UPDATE users SET {elo_assignments}")
    op.execute("DELETE FROM leaderboard_caches")
    op.execute("DELETE FROM season_standings")


def downgrade() -> None:
    op.drop_index("ix_season_standings_background_pool", table_name="season_standings")
    with op.batch_alter_table("season_standings") as batch_op:
        batch_op.drop_index("ix_season_standings_season_mode_background_rank")
        batch_op.drop_constraint("uq_season_user_mode_background", type_="unique")
        batch_op.create_unique_constraint("uq_season_user_mode", ["season_id", "user_id", "mode"])
        batch_op.create_index("ix_season_standings_season_mode_rank", ["season_id", "mode", "rank"])
        batch_op.drop_column("background_pool")

    op.drop_index("ix_leaderboard_caches_background_pool", table_name="leaderboard_caches")
    with op.batch_alter_table("leaderboard_caches") as batch_op:
        batch_op.drop_constraint("uq_leaderboard_season_mode_background", type_="unique")
        batch_op.create_unique_constraint("uq_leaderboard_season_mode", ["season_id", "mode"])
        batch_op.drop_column("background_pool")

    op.drop_index("ix_battles_background_pool", table_name="battles")
    with op.batch_alter_table("battles") as batch_op:
        batch_op.drop_column("background_pool")

    for column_name in USER_ELO_COLUMNS:
        op.drop_index(f"ix_users_{column_name}_id", table_name="users")
    with op.batch_alter_table("users") as batch_op:
        for column_name in reversed(USER_ELO_COLUMNS):
            batch_op.drop_column(column_name)
