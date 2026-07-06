"""add battle balance adjustments

Revision ID: 0025_battle_balance_adjustments
Revises: 0024_user_last_login_ip
Create Date: 2026-07-03
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0025_battle_balance_adjustments"
down_revision = "0024_user_last_login_ip"
branch_labels = None
depends_on = None


def _table_exists(table_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return table_name in inspector.get_table_names()


def _index_exists(table_name: str, index_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(index["name"] == index_name for index in inspector.get_indexes(table_name))


def upgrade() -> None:
    if not _table_exists("battle_balance_adjustments"):
        op.create_table(
            "battle_balance_adjustments",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("target_type", sa.String(length=16), nullable=False),
            sa.Column("target_key", sa.String(length=160), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("last_decision", sa.String(length=24), nullable=False),
            sa.Column("adjustment_note", sa.Text(), nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("hit_count", sa.Integer(), nullable=False),
            sa.Column("last_stats_json", sa.Text(), nullable=False),
            sa.Column("llm_raw_response", sa.Text(), nullable=True),
            sa.Column("source_window_start", sa.DateTime(timezone=True), nullable=True),
            sa.Column("source_window_end", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_flagged_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("object_adjusted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("target_key", name="uq_battle_balance_adjustments_target_key"),
        )
    if not _index_exists("battle_balance_adjustments", "ix_battle_balance_adjustments_status_expires"):
        op.create_index(
            "ix_battle_balance_adjustments_status_expires",
            "battle_balance_adjustments",
            ["status", "expires_at"],
        )
    if not _index_exists("battle_balance_adjustments", "ix_battle_balance_adjustments_target_type"):
        op.create_index(
            "ix_battle_balance_adjustments_target_type",
            "battle_balance_adjustments",
            ["target_type"],
        )
    if not _index_exists("battle_balance_adjustments", "ix_battle_balance_adjustments_target_key"):
        op.create_index(
            "ix_battle_balance_adjustments_target_key",
            "battle_balance_adjustments",
            ["target_key"],
        )
    if not _index_exists("battle_balance_adjustments", "ix_battle_balance_adjustments_expires_at"):
        op.create_index(
            "ix_battle_balance_adjustments_expires_at",
            "battle_balance_adjustments",
            ["expires_at"],
        )


def downgrade() -> None:
    if _table_exists("battle_balance_adjustments"):
        for index_name in (
            "ix_battle_balance_adjustments_expires_at",
            "ix_battle_balance_adjustments_target_key",
            "ix_battle_balance_adjustments_target_type",
            "ix_battle_balance_adjustments_status_expires",
        ):
            if _index_exists("battle_balance_adjustments", index_name):
                op.drop_index(index_name, table_name="battle_balance_adjustments")
        op.drop_table("battle_balance_adjustments")
