from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    Index,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        Index("ix_users_solo_elo_id", "solo_elo", "id"),
        Index("ix_users_team_elo_id", "team_elo", "id"),
        Index("ix_users_solo_reality_elo_id", "solo_reality_elo", "id"),
        Index("ix_users_solo_history_elo_id", "solo_history_elo", "id"),
        Index("ix_users_solo_fantasy_elo_id", "solo_fantasy_elo", "id"),
        Index("ix_users_team_reality_elo_id", "team_reality_elo", "id"),
        Index("ix_users_team_history_elo_id", "team_history_elo", "id"),
        Index("ix_users_team_fantasy_elo_id", "team_fantasy_elo", "id"),
        Index("ix_users_last_login_ip", "last_login_ip"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    login: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    nickname: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    is_banned: Mapped[bool] = mapped_column(Boolean, default=False)
    solo_elo: Mapped[int] = mapped_column(Integer, default=1000)
    team_elo: Mapped[int] = mapped_column(Integer, default=1000)
    solo_reality_elo: Mapped[int] = mapped_column(Integer, default=1000)
    solo_history_elo: Mapped[int] = mapped_column(Integer, default=1000)
    solo_fantasy_elo: Mapped[int] = mapped_column(Integer, default=1000)
    team_reality_elo: Mapped[int] = mapped_column(Integer, default=1000)
    team_history_elo: Mapped[int] = mapped_column(Integer, default=1000)
    team_fantasy_elo: Mapped[int] = mapped_column(Integer, default=1000)
    battle_chances: Mapped[int] = mapped_column(Integer, default=5)
    battle_chances_date: Mapped[date] = mapped_column(Date, default=date.today)
    stamina: Mapped[int] = mapped_column(Integer, default=30)
    stamina_date: Mapped[date] = mapped_column(Date, default=date.today)
    permanent_stamina: Mapped[int] = mapped_column(Integer, default=0)
    # Legacy columns are retained so the additive migration stays reversible.
    stamina_reserve: Mapped[int] = mapped_column(Integer, default=0)
    stamina_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    diamonds: Mapped[int] = mapped_column(Integer, default=0)
    wish_points: Mapped[int] = mapped_column(Integer, default=0)
    object_storage_bonus: Mapped[int] = mapped_column(Integer, default=0)
    craft_category_inheritance_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    sync_count: Mapped[int] = mapped_column(Integer, default=0)
    sync_count_date: Mapped[date] = mapped_column(Date, default=date.today)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)


class GameObject(Base):
    __tablename__ = "objects"
    __table_args__ = (
        UniqueConstraint("name", "type", name="uq_object_name_type"),
        Index("ix_objects_type_name", "type", "name"),
        Index("ix_objects_source", "source"),
        Index("ix_objects_source_key_unique", "source_key", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), index=True)
    emoji: Mapped[str] = mapped_column(String(64))
    type: Mapped[str] = mapped_column(String(24), index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    character_summary: Mapped[str | None] = mapped_column(String(80), nullable=True)
    background: Mapped[str | None] = mapped_column(String(20), nullable=True)
    specialty: Mapped[str | None] = mapped_column(String(120), nullable=True)
    weakness: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source: Mapped[str] = mapped_column(String(24), default="llm")
    source_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_banned: Mapped[bool] = mapped_column(Boolean, default=False)
    ban_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    banned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    banned_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    first_discoverer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    first_discoverer_nickname: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Recipe(Base):
    __tablename__ = "recipes"
    __table_args__ = (
        UniqueConstraint("operation", "ingredient_a_id", "ingredient_b_id", name="uq_recipe_operation_pair"),
        Index("ix_recipes_updated_id", "updated_at", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    operation: Mapped[str] = mapped_column(String(16), default="add")
    ingredient_a_id: Mapped[int] = mapped_column(ForeignKey("objects.id"), index=True)
    ingredient_b_id: Mapped[int] = mapped_column(ForeignKey("objects.id"), index=True)
    result_object_id: Mapped[int | None] = mapped_column(ForeignKey("objects.id"), nullable=True)
    failed: Mapped[bool] = mapped_column(Boolean, default=False)
    failure_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    llm_raw_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PlayerDiscovery(Base):
    __tablename__ = "player_discoveries"
    __table_args__ = (UniqueConstraint("user_id", "object_id", name="uq_player_object"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    object_id: Mapped[int] = mapped_column(ForeignKey("objects.id"), index=True)
    method: Mapped[str] = mapped_column(String(24), default="system")
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ObjectCategory(Base):
    __tablename__ = "object_categories"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_object_category_user_name"),
        Index("ix_object_categories_user_name", "user_id", "name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ObjectCategoryAssignment(Base):
    __tablename__ = "object_category_assignments"
    __table_args__ = (
        UniqueConstraint("user_id", "object_id", "category_id", name="uq_object_category_assignment"),
        Index("ix_object_category_assignments_user_object", "user_id", "object_id"),
        Index("ix_object_category_assignments_user_category", "user_id", "category_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    object_id: Mapped[int] = mapped_column(ForeignKey("objects.id"), index=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("object_categories.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PlayerObjectPreference(Base):
    __tablename__ = "player_object_preferences"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    category_tab_order_json: Mapped[str] = mapped_column(Text, default="[]")
    object_order_json: Mapped[str] = mapped_column(Text, default="[]")
    object_groups_json: Mapped[str] = mapped_column(Text, default="[]")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PlayerBitmap(Base):
    __tablename__ = "player_bitmaps"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    bits: Mapped[bytes] = mapped_column(LargeBinary, default=b"")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PlazaDisplay(Base):
    __tablename__ = "plaza_displays"
    __table_args__ = (
        UniqueConstraint("user_id", name="uq_plaza_display_user"),
        Index("ix_plaza_displays_object_updated", "object_id", "updated_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    object_id: Mapped[int] = mapped_column(ForeignKey("objects.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PlazaCraftUse(Base):
    __tablename__ = "plaza_craft_uses"
    __table_args__ = (
        Index("ix_plaza_craft_uses_user_date", "user_id", "usage_date"),
        Index("ix_plaza_craft_uses_hotness", "display_user_id", "display_object_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    display_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    display_object_id: Mapped[int] = mapped_column(ForeignKey("objects.id"), index=True)
    plaza_display_id: Mapped[int | None] = mapped_column(ForeignKey("plaza_displays.id"), nullable=True)
    operation: Mapped[str] = mapped_column(String(16), default="add")
    result_status: Mapped[str] = mapped_column(String(16), default="pending")
    result_object_id: Mapped[int | None] = mapped_column(ForeignKey("objects.id"), nullable=True)
    usage_date: Mapped[date] = mapped_column(Date, default=date.today, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PlazaCraftPurchase(Base):
    __tablename__ = "plaza_craft_purchases"
    __table_args__ = (
        Index("ix_plaza_craft_purchases_user_date", "user_id", "purchase_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    purchase_date: Mapped[date] = mapped_column(Date, default=date.today, index=True)
    amount: Mapped[int] = mapped_column(Integer, default=1)
    cost_diamonds: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Bounty(Base):
    __tablename__ = "bounties"
    __table_args__ = (
        Index("ix_bounties_status_created", "status", "created_at"),
        Index("ix_bounties_publisher_date", "publisher_user_id", "publish_date"),
        Index("ix_bounties_claimer_created", "claimer_user_id", "claimed_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    publisher_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    publisher_nickname: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    reward_diamonds: Mapped[int] = mapped_column(Integer)
    payout_diamonds: Mapped[int] = mapped_column(Integer)
    publish_date: Mapped[date] = mapped_column(Date, default=date.today, index=True)
    claimer_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    claimer_nickname: Mapped[str | None] = mapped_column(String(40), nullable=True)
    claimed_object_id: Mapped[int | None] = mapped_column(ForeignKey("objects.id"), nullable=True)
    matched_target_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    claimed_object_snapshot_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class BountyTarget(Base):
    __tablename__ = "bounty_targets"
    __table_args__ = (
        UniqueConstraint("bounty_id", "match_key", name="uq_bounty_target_match"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bounty_id: Mapped[int] = mapped_column(ForeignKey("bounties.id"), index=True)
    target_name: Mapped[str] = mapped_column(String(120))
    match_key: Mapped[str] = mapped_column(String(120), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BountyClaim(Base):
    __tablename__ = "bounty_claims"
    __table_args__ = (
        UniqueConstraint("bounty_id", name="uq_bounty_claim_bounty"),
        Index("ix_bounty_claims_submitter_created", "submitter_user_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bounty_id: Mapped[int] = mapped_column(ForeignKey("bounties.id"), index=True)
    submitter_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    submitter_nickname: Mapped[str] = mapped_column(String(40))
    object_id: Mapped[int] = mapped_column(ForeignKey("objects.id"), index=True)
    matched_target_name: Mapped[str] = mapped_column(String(120))
    payout_diamonds: Mapped[int] = mapped_column(Integer)
    object_snapshot_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BountyTempMaterial(Base):
    __tablename__ = "bounty_temp_materials"
    __table_args__ = (
        UniqueConstraint("bounty_id", name="uq_bounty_temp_material_bounty"),
        Index("ix_bounty_temp_materials_user_status", "user_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bounty_id: Mapped[int] = mapped_column(ForeignKey("bounties.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    object_id: Mapped[int] = mapped_column(ForeignKey("objects.id"), index=True)
    object_snapshot_json: Mapped[str] = mapped_column(Text)
    total_uses: Mapped[int] = mapped_column(Integer, default=3)
    remaining_uses: Mapped[int] = mapped_column(Integer, default=3)
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class BountyTempMaterialUse(Base):
    __tablename__ = "bounty_temp_material_uses"
    __table_args__ = (
        Index("ix_bounty_temp_material_uses_material_created", "temp_material_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    temp_material_id: Mapped[int] = mapped_column(ForeignKey("bounty_temp_materials.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    operation: Mapped[str] = mapped_column(String(16), default="add")
    result_object_id: Mapped[int | None] = mapped_column(ForeignKey("objects.id"), nullable=True)
    remaining_after: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Loadout(Base):
    __tablename__ = "loadouts"
    __table_args__ = (
        UniqueConstraint("user_id", "scene_id", "mode", name="uq_loadout_user_scene_mode"),
        Index("ix_loadouts_scene_mode", "scene_id", "mode"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    scene_id: Mapped[str] = mapped_column(String(64), default="casual", index=True)
    mode: Mapped[str] = mapped_column(String(12), index=True)
    data_json: Mapped[str] = mapped_column(Text)
    review_status: Mapped[str] = mapped_column(String(24), default="not_required")
    review_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_raw_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Battle(Base):
    __tablename__ = "battles"
    __table_args__ = (
        Index("ix_battles_attacker_created", "attacker_id", "created_at"),
        Index("ix_battles_defender_created", "defender_id", "created_at"),
        Index("ix_battles_mode_created", "mode", "created_at"),
        Index("ix_battles_scene_created", "scene_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    attacker_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    defender_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    mode: Mapped[str] = mapped_column(String(12), index=True)
    battle_type: Mapped[str] = mapped_column(String(16), index=True)
    background_pool: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    attacker_snapshot: Mapped[str] = mapped_column(Text)
    defender_snapshot: Mapped[str] = mapped_column(Text)
    scene_id: Mapped[str] = mapped_column(String(64), default="casual", index=True)
    scene_snapshot_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    environment: Mapped[str] = mapped_column(String(80))
    weather: Mapped[str] = mapped_column(String(80))
    winner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    summary: Mapped[str] = mapped_column(String(500))
    attacker_elo_before: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attacker_elo_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    defender_elo_before: Mapped[int | None] = mapped_column(Integer, nullable=True)
    defender_elo_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    llm_raw_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payment_method: Mapped[str] = mapped_column(String(16), default="chance")
    diamond_cost: Mapped[int] = mapped_column(Integer, default=0)
    llm_total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    trophy_status: Mapped[str] = mapped_column(String(24), default="not_applicable")
    trophy_object_id: Mapped[int | None] = mapped_column(ForeignKey("objects.id"), nullable=True)
    trophy_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)
    wish_points_awarded: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BattleImageGeneration(Base):
    __tablename__ = "battle_image_generations"
    __table_args__ = (
        UniqueConstraint("battle_id", "user_id", name="uq_battle_image_generation_battle_user"),
        UniqueConstraint("request_token", name="uq_battle_image_generation_request_token"),
        UniqueConstraint("image_token", name="uq_battle_image_generation_image_token"),
        Index("ix_battle_image_generations_status_updated", "status", "updated_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    battle_id: Mapped[int] = mapped_column(ForeignKey("battles.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="failed", index=True)
    request_token: Mapped[str] = mapped_column(String(64))
    charge_reserved: Mapped[bool] = mapped_column(Boolean, default=False)
    cost_diamonds: Mapped[int] = mapped_column(Integer, default=500)
    image_token: Mapped[str | None] = mapped_column(String(80), nullable=True)
    image_version: Mapped[int] = mapped_column(Integer, default=0)
    style_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_llm_raw_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider: Mapped[str] = mapped_column(String(40), default="volcengine_ark")
    model: Mapped[str] = mapped_column(String(120), default="")
    last_error: Mapped[str | None] = mapped_column(String(240), nullable=True)
    pending_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SceneLeaderboardCache(Base):
    __tablename__ = "scene_leaderboard_caches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    entries_json: Mapped[str] = mapped_column(Text, default="[]")
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CustomBattleScene(Base):
    __tablename__ = "custom_battle_scenes"
    __table_args__ = (
        Index("ix_custom_battle_scenes_creator_status", "creator_user_id", "status"),
        Index("ix_custom_battle_scenes_status_created", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    creator_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    icon: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(Text)
    battle_background: Mapped[str] = mapped_column(String(20))
    review_rules_json: Mapped[str] = mapped_column(Text, default="[]")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(24), default="active", index=True)
    creation_cost_diamonds: Mapped[int] = mapped_column(Integer, default=5000)
    review_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_raw_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    ranking_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    admin_disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    admin_disabled_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    admin_disabled_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SpeedrunRecord(Base):
    __tablename__ = "speedrun_records"
    __table_args__ = (
        UniqueConstraint("user_id", "result_object_id", name="uq_speedrun_user_result"),
        Index("ix_speedrun_records_result_rank", "result_object_id", "step_count", "updated_at", "id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    user_nickname: Mapped[str] = mapped_column(String(40))
    result_object_id: Mapped[int] = mapped_column(ForeignKey("objects.id"), index=True)
    result_snapshot_json: Mapped[str] = mapped_column(Text)
    step_count: Mapped[int] = mapped_column(Integer)
    challenge_count: Mapped[int] = mapped_column(Integer, default=1)
    steps_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SpeedrunChallengeSetting(Base):
    __tablename__ = "speedrun_challenge_settings"

    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    object_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class BattleBalanceAdjustment(Base):
    __tablename__ = "battle_balance_adjustments"
    __table_args__ = (
        UniqueConstraint("target_key", name="uq_battle_balance_adjustments_target_key"),
        Index("ix_battle_balance_adjustments_status_expires", "status", "expires_at"),
        Index("ix_battle_balance_adjustments_target_type", "target_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_type: Mapped[str] = mapped_column(String(16))
    target_key: Mapped[str] = mapped_column(String(160), index=True)
    status: Mapped[str] = mapped_column(String(16), default="active")
    last_decision: Mapped[str] = mapped_column(String(24), default="soft_adjust")
    adjustment_note: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    last_stats_json: Mapped[str] = mapped_column(Text, default="{}")
    llm_raw_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_window_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_flagged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    object_adjusted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Season(Base):
    __tablename__ = "seasons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    month: Mapped[str] = mapped_column(String(7), unique=True, index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SeasonStanding(Base):
    __tablename__ = "season_standings"
    __table_args__ = (
        UniqueConstraint("season_id", "user_id", "mode", "background_pool", name="uq_season_user_mode_background"),
        Index("ix_season_standings_season_mode_background_rank", "season_id", "mode", "background_pool", "rank"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    season_id: Mapped[int] = mapped_column(ForeignKey("seasons.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    mode: Mapped[str] = mapped_column(String(12), index=True)
    background_pool: Mapped[str] = mapped_column(String(20), default="现实", index=True)
    final_elo: Mapped[int] = mapped_column(Integer)
    rank: Mapped[int] = mapped_column(Integer)
    archived_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LeaderboardCache(Base):
    __tablename__ = "leaderboard_caches"
    __table_args__ = (UniqueConstraint("season_id", "mode", "background_pool", name="uq_leaderboard_season_mode_background"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    season_id: Mapped[int] = mapped_column(ForeignKey("seasons.id"), index=True)
    mode: Mapped[str] = mapped_column(String(12), index=True)
    background_pool: Mapped[str] = mapped_column(String(20), default="现实", index=True)
    entries_json: Mapped[str] = mapped_column(Text)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DailyContest(Base):
    __tablename__ = "daily_contests"
    __table_args__ = (
        UniqueConstraint("contest_date", name="uq_daily_contest_date"),
        Index("ix_daily_contests_date", "contest_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contest_date: Mapped[date] = mapped_column(Date)
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text)
    judging_goal: Mapped[str] = mapped_column(String(240))
    constraints_json: Mapped[str] = mapped_column(Text)
    llm_raw_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    leaderboard_version: Mapped[int] = mapped_column(Integer, default=0)
    reward_status: Mapped[str] = mapped_column(String(24), default="pending")
    reward_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    reward_granted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class DailyContestSubmission(Base):
    __tablename__ = "daily_contest_submissions"
    __table_args__ = (
        Index("ix_daily_contest_submissions_contest_rank", "contest_id", "entered_leaderboard", "final_rank"),
        Index("ix_daily_contest_submissions_user_contest", "user_id", "contest_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contest_id: Mapped[int] = mapped_column(ForeignKey("daily_contests.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    user_nickname: Mapped[str] = mapped_column(String(40))
    object_id: Mapped[int] = mapped_column(ForeignKey("objects.id"), index=True)
    object_snapshot_json: Mapped[str] = mapped_column(Text)
    eligible: Mapped[bool] = mapped_column(Boolean, default=False)
    entered_leaderboard: Mapped[bool] = mapped_column(Boolean, default=False)
    final_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    judge_comment: Mapped[str] = mapped_column(Text)
    comparison_json: Mapped[str] = mapped_column(Text)
    leaderboard_version: Mapped[int] = mapped_column(Integer, default=0)
    llm_raw_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reward_status: Mapped[str] = mapped_column(String(24), default="pending")
    reward_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    reward_granted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FriendRequest(Base):
    __tablename__ = "friend_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    from_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    to_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Friendship(Base):
    __tablename__ = "friendships"
    __table_args__ = (UniqueConstraint("user_a_id", "user_b_id", name="uq_friend_pair"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_a_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    user_b_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_user_created", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(24), index=True)
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    related_battle_id: Mapped[int | None] = mapped_column(ForeignKey("battles.id"), nullable=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RedemptionCode(Base):
    __tablename__ = "redemption_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch: Mapped[str] = mapped_column(String(80), index=True)
    code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    reward_chances: Mapped[int] = mapped_column(Integer, default=1)
    reward_diamonds: Mapped[int] = mapped_column(Integer, default=1000)
    redeemed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RedemptionCodeBatch(Base):
    __tablename__ = "redemption_code_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    note: Mapped[str | None] = mapped_column(String(240), nullable=True)
    reward_chances: Mapped[int] = mapped_column(Integer, default=1)
    reward_diamonds: Mapped[int] = mapped_column(Integer, default=1000)
    count: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AdminAudit(Base):
    __tablename__ = "admin_audits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    admin_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    target: Mapped[str] = mapped_column(String(120))
    detail_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LLMProviderSetting(Base):
    __tablename__ = "llm_provider_settings"

    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    provider: Mapped[str] = mapped_column(String(40), default="deepseek")
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class LLMProviderProfile(Base):
    __tablename__ = "llm_provider_profiles"

    provider: Mapped[str] = mapped_column(String(40), primary_key=True)
    model: Mapped[str] = mapped_column(String(120))
    request_parameters_json: Mapped[str] = mapped_column(Text, default="{}")
    diamonds_per_million_tokens: Mapped[int] = mapped_column(Integer, default=9000)
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class LLMTokenUsageRecord(Base):
    __tablename__ = "llm_token_usage_records"
    __table_args__ = (
        Index("ix_llm_token_usage_created", "created_at"),
        Index("ix_llm_token_usage_user_created", "user_id", "created_at"),
        Index("ix_llm_token_usage_feature_created", "feature", "created_at"),
        Index("ix_llm_token_usage_request_id", "request_id"),
        Index("ix_llm_token_usage_model_created", "model", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(24), default="system")
    feature: Mapped[str] = mapped_column(String(80), index=True)
    operation: Mapped[str | None] = mapped_column(String(80), nullable=True)
    provider: Mapped[str] = mapped_column(String(40), default="deepseek")
    model: Mapped[str] = mapped_column(String(120), index=True)
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), index=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    diamonds_per_million_tokens: Mapped[int] = mapped_column(Integer, default=9000)
    raw_usage_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    context_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
