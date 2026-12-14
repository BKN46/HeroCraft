from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


ObjectType = Literal["element", "item", "equipment", "creature", "concept"]
ObjectBackground = Literal["现实", "历史", "幻想", "神话"]
ObjectSource = Literal["system", "llm", "easter_egg"]
RankedBackground = Literal["现实", "历史", "幻想"]
BattleMode = Literal["solo", "team"]
BattleType = Literal["ranked", "casual", "friend"]
BattlePaymentMethod = Literal["chance", "diamonds"]
BattleSceneKind = Literal["strict", "casual"]
BattleSceneSource = Literal["official", "custom"]
CustomBattleSceneStatus = Literal["active", "archived", "admin_disabled"]
CraftOperation = Literal["add", "subtract"]
CraftIngredientSourceType = Literal["owned", "plaza", "bounty_temp"]
PlazaDisplaySort = Literal["hot", "recent"]
TrophyStatus = Literal["not_applicable", "granted", "no_candidate"]


class ErrorResponse(BaseModel):
    error: str
    detail: str | None = None


class EloRatings(BaseModel):
    solo: dict[str, int]
    team: dict[str, int]


class UserPublic(BaseModel):
    id: int
    login: str
    nickname: str
    is_admin: bool
    is_banned: bool = False
    battle_chances: int
    sync_count_today: int
    sync_remaining_today: int
    stamina: int
    stamina_max: int
    stamina_refresh_at: datetime
    permanent_stamina: int
    diamonds: int
    wish_points: int
    object_storage_count: int
    object_storage_limit: int
    craft_category_inheritance_enabled: bool = True
    created_at: datetime
    last_login_at: datetime | None = None


class AuthRequest(BaseModel):
    login: str = Field(min_length=3, max_length=80)
    password: str = Field(min_length=8, max_length=128)


class RegisterRequest(AuthRequest):
    nickname: str = Field(min_length=2, max_length=40)


class AuthResponse(BaseModel):
    user: UserPublic


class ProfileUpdateRequest(BaseModel):
    nickname: str | None = Field(default=None, min_length=2, max_length=40)
    craft_category_inheritance_enabled: bool | None = None


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class GameObjectOut(BaseModel):
    id: int
    name: str
    emoji: str
    type: ObjectType
    description: str | None = None
    character_summary: str | None = None
    background: ObjectBackground | None = None
    specialty: str | None = None
    weakness: str | None = None
    source: ObjectSource = "llm"
    is_banned: bool = False
    ban_reason: str | None = None
    banned_at: datetime | None = None
    banned_by_user_id: int | None = None
    first_discoverer_id: int | None = None
    first_discoverer_nickname: str | None = None
    created_at: datetime
    discovered_at: datetime | None = None
    discovery_method: str | None = None
    is_first_discoverer: bool = False
    category_ids: list[int] = Field(default_factory=list)


class ObjectCategoryOut(BaseModel):
    id: int
    name: str
    created_at: datetime
    updated_at: datetime


class ObjectCategoryWriteRequest(BaseModel):
    name: str = Field(min_length=1, max_length=32)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("category name must not be empty")
        if len(normalized) > 32:
            raise ValueError("category name is too long")
        return normalized


class AutoObjectCategoryRequest(ObjectCategoryWriteRequest):
    requirement: str = Field(min_length=1, max_length=50)

    @field_validator("requirement")
    @classmethod
    def normalize_requirement(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("category requirement must not be empty")
        if len(normalized) > 50:
            raise ValueError("category requirement is too long")
        return normalized


class AutoObjectCategoryResponse(BaseModel):
    category: ObjectCategoryOut
    cost_diamonds: int
    diamonds: int
    evaluated_count: int
    matched_count: int
    assigned_count: int
    matched_object_ids: list[int] = Field(default_factory=list)


class ObjectCategoryAssignmentRequest(BaseModel):
    category_ids: list[int] = Field(default_factory=list)

    @field_validator("category_ids")
    @classmethod
    def ids_must_be_positive(cls, value: list[int]) -> list[int]:
        if any(item <= 0 for item in value):
            raise ValueError("category ids must be positive")
        return list(dict.fromkeys(value))


class ObjectGroupPreference(BaseModel):
    id: str = ""
    object_ids: list[int] = Field(default_factory=list, max_length=200)

    @field_validator("id", mode="before")
    @classmethod
    def normalize_id(cls, value: object) -> str:
        return value.strip()[:64] if isinstance(value, str) else ""

    @field_validator("object_ids")
    @classmethod
    def object_ids_must_be_positive(cls, value: list[int]) -> list[int]:
        return list(dict.fromkeys(item for item in value if item > 0))


class ObjectPreferencePayload(BaseModel):
    category_tab_order: list[str] = Field(default_factory=list, max_length=200)
    object_order: list[int] = Field(default_factory=list, max_length=5000)
    object_groups: list[ObjectGroupPreference] = Field(default_factory=list, max_length=500)

    @field_validator("category_tab_order")
    @classmethod
    def tab_ids_must_be_short(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if item.strip() and len(item.strip()) <= 48]

    @field_validator("object_order")
    @classmethod
    def object_ids_must_be_positive(cls, value: list[int]) -> list[int]:
        return list(dict.fromkeys(item for item in value if item > 0))


class ObjectPreferenceOut(ObjectPreferencePayload):
    updated_at: datetime | None = None


class CraftSourceOut(BaseModel):
    operation: CraftOperation = "add"
    ingredient_a: GameObjectOut
    ingredient_b: GameObjectOut


class ObjectDetailOut(GameObjectOut):
    craft_sources: list[CraftSourceOut] = Field(default_factory=list)


class ObjectListResponse(BaseModel):
    items: list[GameObjectOut]
    total: int
    limit: int
    offset: int


class ObjectDestroyResponse(BaseModel):
    ok: bool
    destroyed_object_id: int
    wish_points: int
    object_storage_count: int
    object_storage_limit: int


class WishLampRequest(BaseModel):
    wish: str = Field(min_length=1, max_length=20)

    @field_validator("wish")
    @classmethod
    def normalize_wish(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("wish must not be empty")
        if len(normalized) > 20:
            raise ValueError("wish is too long")
        return normalized


class WishLampResponse(BaseModel):
    object: GameObjectOut
    cost_wish_points: int
    wish_points: int
    first_discovery: bool
    twist_note: str


class BattleSceneOut(BaseModel):
    id: str
    icon: str
    title: str
    description: str
    kind: BattleSceneKind
    source: BattleSceneSource = "official"
    creator_user_id: int | None = None
    creator_nickname: str | None = None
    heat: int = 0
    revision: int = 1


class CustomBattleSceneRequest(BaseModel):
    icon: str = Field(min_length=1, max_length=16)
    title: str = Field(min_length=2, max_length=40)
    description: str = Field(min_length=20, max_length=300)


class CustomBattleSceneManageOut(BattleSceneOut):
    status: CustomBattleSceneStatus
    review_reason: str | None = None
    next_edit_at: datetime
    description_edit_window_ends_at: datetime
    in_description_edit_window: bool
    can_edit: bool
    can_restore: bool
    admin_disabled_reason: str | None = None
    created_at: datetime
    updated_at: datetime


class CustomBattleSceneMutationResponse(BaseModel):
    scene: CustomBattleSceneManageOut
    diamonds: int


class AdminCustomBattleSceneActionRequest(BaseModel):
    status: Literal["active", "admin_disabled"]
    reason: str = Field(min_length=1, max_length=240)


class CraftIngredientSource(BaseModel):
    object_id: int
    source: CraftIngredientSourceType = "owned"
    plaza_display_id: int | None = None
    bounty_temp_material_id: int | None = None

    @field_validator("object_id")
    @classmethod
    def object_id_must_be_positive(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("object id must be positive")
        return value

    @field_validator("plaza_display_id")
    @classmethod
    def plaza_display_id_must_be_positive(cls, value: int | None) -> int | None:
        if value is not None and value <= 0:
            raise ValueError("plaza display id must be positive")
        return value

    @field_validator("bounty_temp_material_id")
    @classmethod
    def bounty_temp_material_id_must_be_positive(cls, value: int | None) -> int | None:
        if value is not None and value <= 0:
            raise ValueError("bounty temp material id must be positive")
        return value


class CraftRequest(BaseModel):
    ingredient_ids: list[int] | None = Field(default=None, min_length=2, max_length=2)
    ingredient_sources: list[CraftIngredientSource] | None = Field(default=None, min_length=2, max_length=2)
    operation: CraftOperation = "add"

    @field_validator("ingredient_ids")
    @classmethod
    def ids_must_be_positive(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return value
        if any(item <= 0 for item in value):
            raise ValueError("object ids must be positive")
        return value


class CraftResponse(BaseModel):
    success: bool
    result: GameObjectOut | None = None
    failure_reason: str | None = None
    cached: bool
    new_discovery: bool = False
    first_discovery: bool = False
    plaza_craft_remaining_today: int | None = None


class SpeedrunStepTokenIn(BaseModel):
    token: str = Field(min_length=1, max_length=12000)


class SpeedrunCraftRequest(BaseModel):
    step_index: int = Field(ge=1)
    inventory_object_ids: list[int] = Field(min_length=4, max_length=500)
    previous_step_token: str | None = Field(default=None, max_length=12000)
    ingredient_ids: list[int] = Field(min_length=2, max_length=2)
    operation: CraftOperation = "add"

    @field_validator("inventory_object_ids", "ingredient_ids")
    @classmethod
    def object_ids_must_be_positive(cls, value: list[int]) -> list[int]:
        if any(item <= 0 for item in value):
            raise ValueError("object ids must be positive")
        return value


class SpeedrunStepOut(BaseModel):
    step_index: int
    operation: CraftOperation = "add"
    ingredient_a: GameObjectOut
    ingredient_b: GameObjectOut
    success: bool
    result: GameObjectOut | None = None
    failure_reason: str | None = None
    cached: bool = False
    new_discovery: bool = False
    first_discovery: bool = False
    step_token: str
    inventory_object_ids: list[int]


class SpeedrunCraftResponse(CraftResponse):
    step: SpeedrunStepOut
    step_token: str
    inventory_object_ids: list[int]


class SpeedrunSubmitRequest(BaseModel):
    result_object_id: int = Field(gt=0)
    steps: list[SpeedrunStepTokenIn] = Field(min_length=1, max_length=200)


class SpeedrunObjectSnapshotOut(BaseModel):
    id: int
    name: str
    emoji: str
    type: ObjectType
    description: str | None = None
    character_summary: str | None = None
    background: ObjectBackground | None = None
    specialty: str | None = None
    weakness: str | None = None
    is_banned: bool = False


class SpeedrunHistoryStepOut(BaseModel):
    step_index: int
    operation: CraftOperation = "add"
    ingredient_a: SpeedrunObjectSnapshotOut
    ingredient_b: SpeedrunObjectSnapshotOut
    success: bool
    result: SpeedrunObjectSnapshotOut | None = None
    failure_reason: str | None = None


class SpeedrunRecordOut(BaseModel):
    id: int
    user_id: int
    nickname: str
    result_object: SpeedrunObjectSnapshotOut
    step_count: int
    challenge_count: int
    steps: list[SpeedrunHistoryStepOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class SpeedrunLeaderboardEntry(BaseModel):
    rank: int
    record_id: int
    user_id: int
    nickname: str
    step_count: int
    challenge_count: int
    updated_at: datetime


class SpeedrunLeaderboardResponse(BaseModel):
    object: GameObjectOut
    entries: list[SpeedrunLeaderboardEntry]
    current_player: SpeedrunLeaderboardEntry | None = None
    total_challenge_count: int
    challenger_count: int


class SpeedrunMainChallengeOut(BaseModel):
    object_id: int | None = None
    object: GameObjectOut | None = None
    detail: str | None = None


class SpeedrunBootstrapResponse(BaseModel):
    max_steps: int
    initial_objects: list[GameObjectOut]
    main_challenge: SpeedrunMainChallengeOut
    leaderboard: SpeedrunLeaderboardResponse | None = None


class SpeedrunSubmitResponse(BaseModel):
    record: SpeedrunRecordOut
    improved: bool
    leaderboard: SpeedrunLeaderboardResponse


class AdminSpeedrunMainChallengeRequest(BaseModel):
    object_id: int = Field(gt=0)


class AdminSpeedrunMainChallengeResponse(BaseModel):
    main_challenge: SpeedrunMainChallengeOut


class CraftFailureOut(BaseModel):
    id: int
    operation: CraftOperation = "add"
    ingredient_a: GameObjectOut
    ingredient_b: GameObjectOut
    failure_reason: str | None = None
    created_at: datetime
    updated_at: datetime


class CraftFailureListResponse(BaseModel):
    items: list[CraftFailureOut]
    total: int
    limit: int
    offset: int


class BountyCreateRequest(BaseModel):
    target_names: list[str] = Field(min_length=1, max_length=5)
    reward_diamonds: int = Field(ge=100, le=1_000_000)

    @field_validator("target_names")
    @classmethod
    def target_names_must_be_non_empty(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value if item.strip()]
        if not 1 <= len(normalized) <= 5:
            raise ValueError("target names must contain 1 to 5 values")
        if any(len(item) > 120 for item in normalized):
            raise ValueError("target name is too long")
        return normalized


class BountySubmitRequest(BaseModel):
    object_id: int = Field(gt=0)


class BountyTargetOut(BaseModel):
    id: int
    target_name: str


class BountyOut(BaseModel):
    id: int
    publisher_user_id: int
    publisher_nickname: str
    status: str
    target_names: list[str] = Field(default_factory=list)
    reward_diamonds: int
    payout_diamonds: int
    claimer_user_id: int | None = None
    claimer_nickname: str | None = None
    claimed_object: GameObjectOut | None = None
    matched_target_name: str | None = None
    claimed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class BountyListResponse(BaseModel):
    items: list[BountyOut]
    total: int
    limit: int
    offset: int


class BountyMineResponse(BaseModel):
    published: BountyListResponse
    completed: BountyListResponse


class BountyTempMaterialOut(BaseModel):
    id: int
    bounty_id: int
    object: GameObjectOut
    remaining_uses: int
    total_uses: int
    status: str
    created_at: datetime
    updated_at: datetime


class BountyStatusResponse(BaseModel):
    publish_limit: int
    published_today: int
    remaining_today: int
    temp_materials: list[BountyTempMaterialOut] = Field(default_factory=list)


class BountySubmitResponse(BaseModel):
    bounty: BountyOut
    payout_diamonds: int
    diamonds: int


class BountyCancelResponse(BaseModel):
    bounty: BountyOut
    diamonds: int


class PlazaDisplayOut(BaseModel):
    id: int
    user_id: int
    nickname: str
    object: GameObjectOut
    hotness: int = 0
    created_at: datetime
    updated_at: datetime


class PlazaStatusResponse(BaseModel):
    unlocked: bool
    discovered_count: int
    required_discoveries: int
    daily_limit: int
    used_today: int
    remaining_today: int
    purchased_today: int = 0
    next_purchase_cost: int = 1000
    my_display: PlazaDisplayOut | None = None


class PlazaDisplayListResponse(BaseModel):
    items: list[PlazaDisplayOut]
    total: int
    limit: int
    offset: int


class PlazaDisplaySetRequest(BaseModel):
    object_id: int = Field(gt=0)


class LoadoutMember(BaseModel):
    character_id: int
    equipment_ids: list[int] = Field(default_factory=list, max_length=2)


class LoadoutSaveRequest(BaseModel):
    scene_id: str = "casual"
    members: list[LoadoutMember]


class LoadoutOut(BaseModel):
    mode: BattleMode
    scene_id: str = "casual"
    members: list[LoadoutMember]
    review_status: str = "not_required"
    review_reason: str | None = None
    updated_at: datetime | None = None


class LoadoutDeleteResponse(BaseModel):
    mode: BattleMode
    scene_id: str
    deleted: bool


class SyncPullResponse(BaseModel):
    items: list[GameObjectOut]
    page: int
    page_size: int
    total: int
    sync_count_today: int


class BattleStartRequest(BaseModel):
    mode: BattleMode
    scene_id: str = "casual"
    battle_type: str | None = None


class FriendChallengeRequest(BaseModel):
    friend_id: int
    mode: BattleMode
    scene_id: str = "casual"
    payment_method: BattlePaymentMethod = "chance"


class BattleTrophyObjectOut(BaseModel):
    id: int
    name: str
    emoji: str
    type: ObjectType
    description: str | None = None
    character_summary: str | None = None
    background: ObjectBackground | None = None
    specialty: str | None = None
    weakness: str | None = None
    is_banned: bool = False
    ban_reason: str | None = None
    banned_at: datetime | None = None
    banned_by_user_id: int | None = None


class BattleTrophyOut(BaseModel):
    status: TrophyStatus
    object: BattleTrophyObjectOut | None = None
    reason: str | None = None


BattleImageGenerationStatus = Literal["pending", "ready", "failed"]


class BattleImageGenerationRequest(BaseModel):
    request_token: str = Field(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    style_prompt: str | None = Field(default=None, min_length=1, max_length=1000)

    @field_validator("style_prompt", mode="before")
    @classmethod
    def normalize_style_prompt(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value


class BattleImageGenerationOut(BaseModel):
    status: BattleImageGenerationStatus
    has_image: bool
    image_url: str | None = None
    image_version: int = 0
    cost_diamonds: int = 500
    last_error: str | None = None
    pending_started_at: datetime | None = None
    generated_at: datetime | None = None


class BattleImageGenerationResponse(BaseModel):
    image_generation: BattleImageGenerationOut
    diamonds: int


class BattleOut(BaseModel):
    id: int
    mode: BattleMode
    battle_type: BattleType
    scene_id: str = "casual"
    scene: BattleSceneOut | None = None
    background_pool: ObjectBackground | None = None
    attacker_id: int
    attacker_nickname: str
    defender_id: int
    defender_nickname: str
    winner_user_id: int | None
    environment: str
    weather: str
    summary: str
    attacker_elo_before: int | None
    attacker_elo_after: int | None
    defender_elo_before: int | None
    defender_elo_after: int | None
    llm_raw_response: str | None = None
    llm_latency_ms: int | None = None
    payment_method: BattlePaymentMethod = "chance"
    diamond_cost: int = 0
    llm_total_tokens: int = 0
    attacker_snapshot: dict | None = None
    defender_snapshot: dict | None = None
    trophy: BattleTrophyOut
    wish_points_awarded: int = 0
    image_generation: BattleImageGenerationOut | None = None
    created_at: datetime


class SceneLeaderboardEntry(BaseModel):
    rank: int
    user_id: int
    nickname: str
    wins: int


class SceneLeaderboardResponse(BaseModel):
    scene: BattleSceneOut
    generated_at: datetime
    entries: list[SceneLeaderboardEntry]
    current_player: SceneLeaderboardEntry | None = None


class LeaderboardEntry(BaseModel):
    rank: int
    user_id: int
    nickname: str
    elo: int
    wins: int = 0
    draws: int = 0
    losses: int = 0


class LeaderboardResponse(BaseModel):
    mode: BattleMode
    background: RankedBackground
    season_month: str
    generated_at: datetime
    entries: list[LeaderboardEntry]
    current_player: LeaderboardEntry | None = None


class DailyContestThemeOut(BaseModel):
    id: int
    contest_date: str
    title: str
    description: str
    judging_goal: str
    constraints: list[str]
    reward_status: str
    created_at: datetime


class DailyContestEntryObject(BaseModel):
    id: int
    name: str
    emoji: str
    type: ObjectType
    description: str | None = None
    background: ObjectBackground | None = None
    is_banned: bool = False


class DailyContestLeaderboardEntry(BaseModel):
    rank: int
    submission_id: int
    user_id: int
    nickname: str
    object: DailyContestEntryObject
    judge_comment: str
    created_at: datetime


class DailyContestSubmissionOut(BaseModel):
    id: int
    object: DailyContestEntryObject
    eligible: bool
    entered_leaderboard: bool
    final_rank: int | None = None
    judge_comment: str
    comparison: list[str]
    created_at: datetime


class DailyContestTodayResponse(BaseModel):
    contest: DailyContestThemeOut
    leaderboard: list[DailyContestLeaderboardEntry]
    my_remaining_submissions: int
    my_submission_limit: int
    my_submissions: list[DailyContestSubmissionOut]


class DailyContestSubmitRequest(BaseModel):
    object_id: int = Field(gt=0)


class DailyContestSubmitResponse(DailyContestTodayResponse):
    submission: DailyContestSubmissionOut


class AdminDailyContestUpdateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=240)
    judging_goal: str = Field(min_length=1, max_length=160)
    constraints: list[str] = Field(min_length=2, max_length=4)


class AdminDailyContestUpdateResponse(BaseModel):
    contest: DailyContestThemeOut
    cleared_submissions: int


class AdminPlazaDisplayRemoveResponse(BaseModel):
    ok: bool
    removed_display_id: int
    user_id: int
    object_id: int


class SeasonOut(BaseModel):
    id: int
    month: str
    starts_at: datetime
    ends_at: datetime
    status: str
    archived_at: datetime | None = None


class SeasonStandingOut(BaseModel):
    season_month: str
    mode: BattleMode
    background: RankedBackground
    rank: int
    user_id: int
    nickname: str
    final_elo: int
    archived_at: datetime


class FriendSearchResult(BaseModel):
    id: int
    nickname: str


class FriendRequestCreate(BaseModel):
    to_user_id: int


class FriendRequestAction(BaseModel):
    request_id: int


class FriendOut(BaseModel):
    id: int
    nickname: str


class MessageOut(BaseModel):
    id: int
    kind: str
    title: str
    body: str
    related_battle_id: int | None
    read: bool
    created_at: datetime


class MessageReadResponse(BaseModel):
    ok: bool


class RedeemRequest(BaseModel):
    code: str = Field(min_length=3, max_length=80)


class RedeemResponse(BaseModel):
    reward_diamonds: int
    diamonds: int
    stamina: int
    permanent_stamina: int
    battle_chances: int


class AdminCodeBatchRequest(BaseModel):
    batch: str = Field(min_length=2, max_length=80)
    count: int = Field(ge=1, le=500)
    reward_diamonds: int = Field(ge=1, le=1_000_000)
    expires_at: datetime | None = None
    note: str | None = Field(default=None, max_length=240)


class AdminCodeBatchResponse(BaseModel):
    batch: str
    codes: list[str]


class AdminCodeOut(BaseModel):
    id: int
    batch: str
    code: str
    reward_chances: int
    reward_diamonds: int
    redeemed_by_user_id: int | None = None
    redeemed_at: datetime | None = None
    expires_at: datetime | None = None
    disabled: bool
    created_at: datetime


class AdminCodeListResponse(BaseModel):
    items: list[AdminCodeOut]
    total: int
    limit: int
    offset: int


class AdminCodeBatchOut(BaseModel):
    id: int
    batch: str
    note: str | None = None
    reward_chances: int
    reward_diamonds: int
    count: int
    expires_at: datetime | None = None
    disabled: bool
    created_at: datetime


class AdminDisableCodeRequest(BaseModel):
    disabled: bool = True


class AdminRecipeOut(BaseModel):
    id: int
    operation: CraftOperation = "add"
    ingredient_a: GameObjectOut
    ingredient_b: GameObjectOut
    result: GameObjectOut | None = None
    failed: bool
    failure_reason: str | None = None
    llm_raw_response: str | None = None
    llm_latency_ms: int | None = None
    created_at: datetime
    updated_at: datetime


class AdminRecipeListResponse(BaseModel):
    items: list[AdminRecipeOut]
    total: int
    limit: int
    offset: int


class AdminRecipeCreateRequest(BaseModel):
    operation: CraftOperation = "add"
    ingredient_a_id: int = Field(gt=0)
    ingredient_b_id: int = Field(gt=0)
    result_object_id: int | None = Field(default=None, gt=0)
    failed: bool = False
    failure_reason: str | None = Field(default=None, max_length=240)


class AdminOverviewResponse(BaseModel):
    registered_player_count: int
    active_player_24h_count: int
    object_count: int
    recipe_count: int


class AdminObjectListResponse(BaseModel):
    items: list[GameObjectOut]
    total: int
    limit: int
    offset: int


class AdminCraftPathStepOut(BaseModel):
    step: int
    recipe_id: int
    operation: CraftOperation = "add"
    ingredient_a: GameObjectOut
    ingredient_b: GameObjectOut
    result: GameObjectOut


class AdminCraftPathTreeNodeOut(BaseModel):
    object: GameObjectOut
    recipe_id: int | None = None
    operation: CraftOperation | None = None
    ingredient_a: AdminCraftPathTreeNodeOut | None = None
    ingredient_b: AdminCraftPathTreeNodeOut | None = None
    is_base: bool = False


class AdminCraftPathResponse(BaseModel):
    target: GameObjectOut
    reachable: bool
    elapsed_ms: float
    tree_step_count: int
    unique_step_count: int
    scanned_recipe_count: int
    base_object_ids: list[int]
    steps: list[AdminCraftPathStepOut]
    tree: AdminCraftPathTreeNodeOut | None = None


class AdminObjectUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    emoji: str | None = Field(default=None, min_length=1, max_length=16)
    type: ObjectType | None = None
    description: str | None = None
    character_summary: str | None = Field(default=None, max_length=50)
    background: ObjectBackground | None = None
    specialty: str | None = Field(default=None, max_length=120)
    weakness: str | None = Field(default=None, max_length=120)
    is_banned: bool | None = None
    ban_reason: str | None = Field(default=None, max_length=500)


class AdminRecipeUpdateRequest(BaseModel):
    failed: bool | None = None
    result_object_id: int | None = Field(default=None, gt=0)
    failure_reason: str | None = Field(default=None, max_length=240)


class AdminRegenerateRecipeResponse(BaseModel):
    recipe: AdminRecipeOut
    first_discovery: bool


class AdminPlayerOut(BaseModel):
    id: int
    login: str
    nickname: str
    is_admin: bool
    is_banned: bool
    battle_chances: int
    stamina: int
    stamina_max: int
    stamina_refresh_at: datetime
    permanent_stamina: int
    diamonds: int
    wish_points: int
    discovered_count: int
    battle_count: int
    friend_count: int
    created_at: datetime
    updated_at: datetime
    last_login_at: datetime | None = None
    last_login_ip: str | None = None


class AdminPlayerListResponse(BaseModel):
    items: list[AdminPlayerOut]
    total: int
    limit: int
    offset: int


class AdminAddDiamondsRequest(BaseModel):
    amount: int = Field(ge=1, le=1_000_000)
    note: str | None = Field(default=None, max_length=240)


class AdminAddWishPointsRequest(BaseModel):
    amount: int = Field(ge=1, le=1_000_000)
    note: str | None = Field(default=None, max_length=240)


class AdminResetPasswordRequest(BaseModel):
    new_password: str = Field(min_length=8, max_length=128)


class AdminPlayerBanRequest(BaseModel):
    is_banned: bool
    note: str | None = Field(default=None, max_length=240)


class AdminPlayerNicknameRequest(BaseModel):
    nickname: str = Field(min_length=2, max_length=40)


class AdminPlayerActionResponse(BaseModel):
    player: AdminPlayerOut


class AdminGrantObjectRequest(BaseModel):
    object_id: int = Field(gt=0)
    note: str | None = Field(default=None, max_length=240)


class AdminGrantObjectResponse(BaseModel):
    player: AdminPlayerOut
    object: GameObjectOut
    granted: bool


class WalletExchangeRequest(BaseModel):
    target: Literal["stamina", "battle_chance", "plaza_craft", "object_storage"]
    amount: int = Field(ge=1)

    @model_validator(mode="after")
    def keep_non_stamina_request_limit(self):
        if self.target != "stamina" and self.amount > 1000:
            raise ValueError("non-stamina exchange amount must not exceed 1000")
        return self


class WalletExchangeResponse(BaseModel):
    target: Literal["stamina", "battle_chance", "plaza_craft", "object_storage"]
    amount: int
    cost_diamonds: int
    diamonds: int
    stamina: int
    stamina_max: int
    stamina_refresh_at: datetime
    permanent_stamina: int
    battle_chances: int
    object_storage_count: int
    object_storage_limit: int
    plaza_craft_daily_limit: int
    plaza_craft_used_today: int
    plaza_craft_remaining_today: int
    plaza_craft_purchased_today: int
    plaza_craft_next_cost: int


class AdminAuditOut(BaseModel):
    id: int
    admin_user_id: int | None
    admin_nickname: str | None = None
    action: str
    target: str
    detail_json: str
    created_at: datetime


class AdminAuditListResponse(BaseModel):
    items: list[AdminAuditOut]
    total: int
    limit: int
    offset: int


class AdminMetricTimer(BaseModel):
    count: int
    total_ms: float
    avg_ms: float
    max_ms: float


class AdminDbPoolMetrics(BaseModel):
    status: str
    size: int | None = None
    checked_in: int | None = None
    checked_out: int | None = None
    overflow: int | None = None
    checkout_wait_avg_ms: float = 0
    checkout_wait_max_ms: float = 0
    timeout_count: int = 0


class AdminLlmTokenUsageMetrics(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    by_feature: dict[str, int]


class AdminMetricsResponse(BaseModel):
    started_at: datetime
    uptime_seconds: int
    counters: dict[str, int]
    timers: dict[str, AdminMetricTimer]
    db_pool: AdminDbPoolMetrics
    llm_token_usage: AdminLlmTokenUsageMetrics


class AdminLlmTokenUsageOut(BaseModel):
    id: int
    request_id: str | None
    user_id: int | None
    source: str
    feature: str
    operation: str | None
    provider: str
    model: str
    is_mock: bool
    attempt: int
    status: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    diamonds_per_million_tokens: int
    raw_usage: dict[str, Any] | None = None
    latency_ms: int | None
    error_type: str | None
    error_message: str | None
    context: dict[str, Any] | None = None
    created_at: datetime


class AdminLlmTokenUsageListResponse(BaseModel):
    items: list[AdminLlmTokenUsageOut]
    total: int
    limit: int
    offset: int


LLMProviderName = Literal["deepseek", "qwen", "zhipu"]


class AdminLlmProviderOption(BaseModel):
    name: LLMProviderName
    label: str
    model: str
    configured: bool
    available: bool
    request_parameters: dict[str, Any] = Field(default_factory=dict)
    diamonds_per_million_tokens: int = Field(ge=0, le=1_000_000)
    updated_at: datetime | None = None


class AdminLlmProviderSettingsResponse(BaseModel):
    active_provider: LLMProviderName
    options: list[AdminLlmProviderOption]
    updated_at: datetime | None = None


class AdminLlmProviderUpdateRequest(BaseModel):
    provider: LLMProviderName


class AdminLlmProviderProfileUpdateRequest(BaseModel):
    model: str = Field(min_length=1, max_length=120)
    request_parameters: dict[str, Any] = Field(default_factory=dict)
    diamonds_per_million_tokens: int = Field(ge=0, le=1_000_000)
