"""add bounty system

Revision ID: 0036_bounties
Revises: 0035_scene_battle_system
Create Date: 2026-07-08
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0036_bounties"
down_revision = "0035_scene_battle_system"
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
    if not _table_exists("bounties"):
        op.create_table(
            "bounties",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("publisher_user_id", sa.Integer(), nullable=False),
            sa.Column("publisher_nickname", sa.String(length=40), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
            sa.Column("reward_diamonds", sa.Integer(), nullable=False),
            sa.Column("payout_diamonds", sa.Integer(), nullable=False),
            sa.Column("publish_date", sa.Date(), nullable=False),
            sa.Column("claimer_user_id", sa.Integer(), nullable=True),
            sa.Column("claimer_nickname", sa.String(length=40), nullable=True),
            sa.Column("claimed_object_id", sa.Integer(), nullable=True),
            sa.Column("matched_target_name", sa.String(length=120), nullable=True),
            sa.Column("claimed_object_snapshot_json", sa.Text(), nullable=True),
            sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["publisher_user_id"], ["users.id"]),
            sa.ForeignKeyConstraint(["claimer_user_id"], ["users.id"]),
            sa.ForeignKeyConstraint(["claimed_object_id"], ["objects.id"]),
        )
        op.create_index("ix_bounties_publisher_user_id", "bounties", ["publisher_user_id"])
        op.create_index("ix_bounties_status", "bounties", ["status"])
        op.create_index("ix_bounties_publish_date", "bounties", ["publish_date"])
        op.create_index("ix_bounties_claimer_user_id", "bounties", ["claimer_user_id"])
        op.create_index("ix_bounties_status_created", "bounties", ["status", "created_at"])
        op.create_index("ix_bounties_publisher_date", "bounties", ["publisher_user_id", "publish_date"])
        op.create_index("ix_bounties_claimer_created", "bounties", ["claimer_user_id", "claimed_at"])

    if not _table_exists("bounty_targets"):
        op.create_table(
            "bounty_targets",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("bounty_id", sa.Integer(), nullable=False),
            sa.Column("target_name", sa.String(length=120), nullable=False),
            sa.Column("match_key", sa.String(length=120), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["bounty_id"], ["bounties.id"]),
            sa.UniqueConstraint("bounty_id", "match_key", name="uq_bounty_target_match"),
        )
        op.create_index("ix_bounty_targets_bounty_id", "bounty_targets", ["bounty_id"])
        op.create_index("ix_bounty_targets_match_key", "bounty_targets", ["match_key"])

    if not _table_exists("bounty_claims"):
        op.create_table(
            "bounty_claims",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("bounty_id", sa.Integer(), nullable=False),
            sa.Column("submitter_user_id", sa.Integer(), nullable=False),
            sa.Column("submitter_nickname", sa.String(length=40), nullable=False),
            sa.Column("object_id", sa.Integer(), nullable=False),
            sa.Column("matched_target_name", sa.String(length=120), nullable=False),
            sa.Column("payout_diamonds", sa.Integer(), nullable=False),
            sa.Column("object_snapshot_json", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["bounty_id"], ["bounties.id"]),
            sa.ForeignKeyConstraint(["submitter_user_id"], ["users.id"]),
            sa.ForeignKeyConstraint(["object_id"], ["objects.id"]),
            sa.UniqueConstraint("bounty_id", name="uq_bounty_claim_bounty"),
        )
        op.create_index("ix_bounty_claims_bounty_id", "bounty_claims", ["bounty_id"])
        op.create_index("ix_bounty_claims_submitter_user_id", "bounty_claims", ["submitter_user_id"])
        op.create_index("ix_bounty_claims_object_id", "bounty_claims", ["object_id"])
        op.create_index("ix_bounty_claims_submitter_created", "bounty_claims", ["submitter_user_id", "created_at"])

    if not _table_exists("bounty_temp_materials"):
        op.create_table(
            "bounty_temp_materials",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("bounty_id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("object_id", sa.Integer(), nullable=False),
            sa.Column("object_snapshot_json", sa.Text(), nullable=False),
            sa.Column("total_uses", sa.Integer(), nullable=False, server_default="3"),
            sa.Column("remaining_uses", sa.Integer(), nullable=False, server_default="3"),
            sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["bounty_id"], ["bounties.id"]),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.ForeignKeyConstraint(["object_id"], ["objects.id"]),
            sa.UniqueConstraint("bounty_id", name="uq_bounty_temp_material_bounty"),
        )
        op.create_index("ix_bounty_temp_materials_bounty_id", "bounty_temp_materials", ["bounty_id"])
        op.create_index("ix_bounty_temp_materials_user_id", "bounty_temp_materials", ["user_id"])
        op.create_index("ix_bounty_temp_materials_object_id", "bounty_temp_materials", ["object_id"])
        op.create_index("ix_bounty_temp_materials_status", "bounty_temp_materials", ["status"])
        op.create_index("ix_bounty_temp_materials_user_status", "bounty_temp_materials", ["user_id", "status"])

    if not _table_exists("bounty_temp_material_uses"):
        op.create_table(
            "bounty_temp_material_uses",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("temp_material_id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("operation", sa.String(length=16), nullable=False, server_default="add"),
            sa.Column("result_object_id", sa.Integer(), nullable=True),
            sa.Column("remaining_after", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["temp_material_id"], ["bounty_temp_materials.id"]),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.ForeignKeyConstraint(["result_object_id"], ["objects.id"]),
        )
        op.create_index("ix_bounty_temp_material_uses_temp_material_id", "bounty_temp_material_uses", ["temp_material_id"])
        op.create_index("ix_bounty_temp_material_uses_user_id", "bounty_temp_material_uses", ["user_id"])
        op.create_index("ix_bounty_temp_material_uses_material_created", "bounty_temp_material_uses", ["temp_material_id", "created_at"])


def downgrade() -> None:
    for table_name, indexes in (
        (
            "bounty_temp_material_uses",
            (
                "ix_bounty_temp_material_uses_material_created",
                "ix_bounty_temp_material_uses_user_id",
                "ix_bounty_temp_material_uses_temp_material_id",
            ),
        ),
        (
            "bounty_temp_materials",
            (
                "ix_bounty_temp_materials_user_status",
                "ix_bounty_temp_materials_status",
                "ix_bounty_temp_materials_object_id",
                "ix_bounty_temp_materials_user_id",
                "ix_bounty_temp_materials_bounty_id",
            ),
        ),
        (
            "bounty_claims",
            (
                "ix_bounty_claims_submitter_created",
                "ix_bounty_claims_object_id",
                "ix_bounty_claims_submitter_user_id",
                "ix_bounty_claims_bounty_id",
            ),
        ),
        (
            "bounty_targets",
            (
                "ix_bounty_targets_match_key",
                "ix_bounty_targets_bounty_id",
            ),
        ),
        (
            "bounties",
            (
                "ix_bounties_claimer_created",
                "ix_bounties_publisher_date",
                "ix_bounties_status_created",
                "ix_bounties_claimer_user_id",
                "ix_bounties_publish_date",
                "ix_bounties_status",
                "ix_bounties_publisher_user_id",
            ),
        ),
    ):
        if _table_exists(table_name):
            for index_name in indexes:
                if _index_exists(table_name, index_name):
                    op.drop_index(index_name, table_name=table_name)
            op.drop_table(table_name)
