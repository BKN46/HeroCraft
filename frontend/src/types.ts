export type ObjectType = "element" | "item" | "equipment" | "creature" | "concept";
export type ObjectSource = "system" | "llm" | "easter_egg";
export type BattleMode = "solo" | "team";
export type BattleType = "ranked" | "casual" | "friend";
export type BattlePaymentMethod = "chance" | "diamonds";
export type CraftOperation = "add" | "subtract";
export type CraftIngredientSourceType = "owned" | "plaza";
export type PlazaSortMode = "hot" | "recent";
export type RankedBackground = "现实" | "历史" | "幻想";
export type EloRatings = Record<BattleMode, Record<RankedBackground, number>>;

export interface User {
  id: number;
  login: string;
  nickname: string;
  is_admin: boolean;
  is_banned: boolean;
  solo_elo: number;
  team_elo: number;
  elo_ratings: EloRatings;
  battle_chances: number;
  sync_count_today: number;
  sync_remaining_today: number;
  stamina: number;
  stamina_max: number;
  stamina_next_recovery_at?: string | null;
  stamina_reserve: number;
  stamina_reserve_max: number;
  stamina_reserve_next_recovery_at?: string | null;
  diamonds: number;
  wish_points: number;
  object_storage_count: number;
  object_storage_limit: number;
  craft_category_inheritance_enabled: boolean;
  created_at: string;
  last_login_at?: string | null;
}

export interface GameObject {
  id: number;
  name: string;
  emoji: string;
  type: ObjectType;
  description?: string | null;
  character_summary?: string | null;
  background?: string | null;
  specialty?: string | null;
  weakness?: string | null;
  source?: ObjectSource;
  is_banned: boolean;
  ban_reason?: string | null;
  banned_at?: string | null;
  banned_by_user_id?: number | null;
  first_discoverer_id?: number | null;
  first_discoverer_nickname?: string | null;
  created_at: string;
  discovered_at?: string | null;
  discovery_method?: string | null;
  is_first_discoverer?: boolean;
  category_ids: number[];
}

export interface ObjectCategory {
  id: number;
  name: string;
  created_at: string;
  updated_at: string;
}

export interface AutoObjectCategoryResponse {
  category: ObjectCategory;
  cost_diamonds: number;
  diamonds: number;
  evaluated_count: number;
  matched_count: number;
  assigned_count: number;
  matched_object_ids: number[];
}

export interface ObjectListResponse {
  items: GameObject[];
  total: number;
  limit: number;
  offset: number;
}

export interface ObjectDestroyResponse {
  ok: boolean;
  destroyed_object_id: number;
  wish_points: number;
  object_storage_count: number;
  object_storage_limit: number;
}

export interface WishLampResponse {
  object: GameObject;
  cost_wish_points: number;
  wish_points: number;
  first_discovery: boolean;
  twist_note: string;
}

export interface ObjectPreferences {
  category_tab_order: string[];
  object_order: number[];
  object_groups: ObjectGroupPreference[];
  updated_at?: string | null;
}

export interface ObjectGroupPreference {
  id: string;
  object_ids: number[];
}

export interface CraftSource {
  operation: CraftOperation;
  ingredient_a: GameObject;
  ingredient_b: GameObject;
}

export interface ObjectDetail extends GameObject {
  craft_sources: CraftSource[];
}

export interface CraftResponse {
  success: boolean;
  result?: GameObject | null;
  failure_reason?: string | null;
  cached: boolean;
  new_discovery: boolean;
  first_discovery: boolean;
  plaza_craft_remaining_today?: number | null;
}

export interface CraftIngredientSource {
  object_id: number;
  source: CraftIngredientSourceType;
  plaza_display_id?: number | null;
}

export interface CraftFailure {
  id: number;
  operation: CraftOperation;
  ingredient_a: GameObject;
  ingredient_b: GameObject;
  failure_reason?: string | null;
  created_at: string;
  updated_at: string;
}

export interface CraftFailureListResponse {
  items: CraftFailure[];
  total: number;
  limit: number;
  offset: number;
}

export interface PlazaDisplay {
  id: number;
  user_id: number;
  nickname: string;
  object: GameObject;
  hotness: number;
  created_at: string;
  updated_at: string;
}

export interface PlazaStatus {
  unlocked: boolean;
  discovered_count: number;
  required_discoveries: number;
  daily_limit: number;
  used_today: number;
  remaining_today: number;
  purchased_today: number;
  next_purchase_cost: number;
  my_display?: PlazaDisplay | null;
}

export interface PlazaDisplayListResponse {
  items: PlazaDisplay[];
  total: number;
  limit: number;
  offset: number;
}

export type WalletExchangeTarget = "stamina" | "battle_chance" | "plaza_craft" | "object_storage";

export interface WalletExchangeResponse {
  target: WalletExchangeTarget;
  amount: number;
  cost_diamonds: number;
  diamonds: number;
  stamina: number;
  stamina_max: number;
  stamina_next_recovery_at?: string | null;
  stamina_reserve: number;
  stamina_reserve_max: number;
  stamina_reserve_next_recovery_at?: string | null;
  battle_chances: number;
  object_storage_count: number;
  object_storage_limit: number;
  plaza_craft_daily_limit: number;
  plaza_craft_used_today: number;
  plaza_craft_remaining_today: number;
  plaza_craft_purchased_today: number;
  plaza_craft_next_cost: number;
}

export interface LoadoutMember {
  character_id: number;
  equipment_ids: number[];
}

export interface Loadout {
  mode: BattleMode;
  members: LoadoutMember[];
  updated_at?: string | null;
}

export type TrophyStatus = "not_applicable" | "granted" | "no_candidate";

export interface BattleTrophyObject {
  id: number;
  name: string;
  emoji: string;
  type: ObjectType;
  description?: string | null;
  character_summary?: string | null;
  background?: string | null;
  specialty?: string | null;
  weakness?: string | null;
}

export interface BattleTrophy {
  status: TrophyStatus;
  object?: BattleTrophyObject | null;
  reason?: string | null;
}

export interface Battle {
  id: number;
  mode: BattleMode;
  battle_type: BattleType;
  payment_method: BattlePaymentMethod;
  diamond_cost: number;
  llm_total_tokens: number;
  background_pool?: string | null;
  attacker_id: number;
  attacker_nickname: string;
  defender_id: number;
  defender_nickname: string;
  winner_user_id: number | null;
  environment: string;
  weather: string;
  summary: string;
  attacker_elo_before?: number | null;
  attacker_elo_after?: number | null;
  defender_elo_before?: number | null;
  defender_elo_after?: number | null;
  llm_raw_response?: string | null;
  llm_latency_ms?: number | null;
  attacker_snapshot?: BattleSnapshot | null;
  defender_snapshot?: BattleSnapshot | null;
  trophy?: BattleTrophy | null;
  created_at: string;
}

export interface BattleSnapshot {
  mode: BattleMode;
  battle_pool?: string | null;
  members: Array<{
    character?: Partial<GameObject>;
    equipment: Array<Partial<GameObject>>;
  }>;
}

export interface LeaderboardEntry {
  rank: number;
  user_id: number;
  nickname: string;
  elo: number;
  wins: number;
  draws: number;
  losses: number;
}

export interface LeaderboardResponse {
  mode: BattleMode;
  background: RankedBackground;
  season_month: string;
  generated_at: string;
  entries: LeaderboardEntry[];
  current_player?: LeaderboardEntry | null;
}

export interface DailyContestTheme {
  id: number;
  contest_date: string;
  title: string;
  description: string;
  judging_goal: string;
  constraints: string[];
  reward_status: string;
  created_at: string;
}

export type DailyContestObject = Pick<GameObject, "id" | "name" | "emoji" | "type" | "description" | "background" | "is_banned">;

export interface DailyContestLeaderboardEntry {
  rank: number;
  submission_id: number;
  user_id: number;
  nickname: string;
  object: DailyContestObject;
  judge_comment: string;
  created_at: string;
}

export interface DailyContestSubmission {
  id: number;
  object: DailyContestObject;
  eligible: boolean;
  entered_leaderboard: boolean;
  final_rank?: number | null;
  judge_comment: string;
  comparison: string[];
  created_at: string;
}

export interface DailyContestTodayResponse {
  contest: DailyContestTheme;
  leaderboard: DailyContestLeaderboardEntry[];
  my_remaining_submissions: number;
  my_submission_limit: number;
  my_submissions: DailyContestSubmission[];
}

export interface DailyContestSubmitResponse extends DailyContestTodayResponse {
  submission: DailyContestSubmission;
}

export interface AdminDailyContestUpdateResponse {
  contest: DailyContestTheme;
  cleared_submissions: number;
}

export interface Friend {
  id: number;
  nickname: string;
  solo_elo: number;
  team_elo: number;
  elo_ratings: EloRatings;
}

export interface Message {
  id: number;
  kind: string;
  title: string;
  body: string;
  related_battle_id?: number | null;
  read: boolean;
  created_at: string;
}

export interface AdminRecipe {
  id: number;
  operation: CraftOperation;
  ingredient_a: GameObject;
  ingredient_b: GameObject;
  result?: GameObject | null;
  failed: boolean;
  failure_reason?: string | null;
  llm_raw_response?: string | null;
  llm_latency_ms?: number | null;
  created_at: string;
  updated_at: string;
}

export interface AdminRecipeListResponse {
  items: AdminRecipe[];
  total: number;
  limit: number;
  offset: number;
}

export type AdminRecipeCreatePayload = {
  operation: CraftOperation;
  ingredient_a_id: number;
  ingredient_b_id: number;
  result_object_id?: number | null;
  failed?: boolean;
  failure_reason?: string | null;
};

export interface AdminOverview {
  registered_player_count: number;
  active_player_24h_count: number;
  object_count: number;
  recipe_count: number;
}

export interface AdminObjectListResponse {
  items: GameObject[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminCraftPathStep {
  step: number;
  recipe_id: number;
  operation: CraftOperation;
  ingredient_a: GameObject;
  ingredient_b: GameObject;
  result: GameObject;
}

export interface AdminCraftPathTreeNode {
  object: GameObject;
  recipe_id?: number | null;
  operation?: CraftOperation | null;
  ingredient_a?: AdminCraftPathTreeNode | null;
  ingredient_b?: AdminCraftPathTreeNode | null;
  is_base: boolean;
}

export interface AdminCraftPathResponse {
  target: GameObject;
  reachable: boolean;
  elapsed_ms: number;
  tree_step_count: number;
  unique_step_count: number;
  scanned_recipe_count: number;
  base_object_ids: number[];
  steps: AdminCraftPathStep[];
  tree?: AdminCraftPathTreeNode | null;
}

export type AdminObjectUpdatePayload = Partial<{
  name: string;
  emoji: string;
  type: ObjectType;
  description: string | null;
  character_summary: string | null;
  background: string | null;
  specialty: string | null;
  weakness: string | null;
  is_banned: boolean;
  ban_reason: string | null;
}>;

export interface AdminCode {
  id: number;
  batch: string;
  code: string;
  reward_chances: number;
  reward_diamonds: number;
  redeemed_by_user_id?: number | null;
  redeemed_at?: string | null;
  expires_at?: string | null;
  disabled: boolean;
  created_at: string;
}

export interface AdminCodeListResponse {
  items: AdminCode[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminCodeBatch {
  id: number;
  batch: string;
  note?: string | null;
  reward_chances: number;
  reward_diamonds: number;
  count: number;
  expires_at?: string | null;
  disabled: boolean;
  created_at: string;
}

export interface AdminPlayer {
  id: number;
  login: string;
  nickname: string;
  is_admin: boolean;
  is_banned: boolean;
  solo_elo: number;
  team_elo: number;
  elo_ratings: EloRatings;
  battle_chances: number;
  stamina: number;
  stamina_max: number;
  stamina_next_recovery_at?: string | null;
  stamina_reserve: number;
  stamina_reserve_max: number;
  stamina_reserve_next_recovery_at?: string | null;
  diamonds: number;
  wish_points: number;
  discovered_count: number;
  battle_count: number;
  friend_count: number;
  created_at: string;
  updated_at: string;
  last_login_at?: string | null;
  last_login_ip?: string | null;
}

export interface AdminPlayerListResponse {
  items: AdminPlayer[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminPlayerActionResponse {
  player: AdminPlayer;
}

export interface AdminGrantObjectResponse {
  player: AdminPlayer;
  object: GameObject;
  granted: boolean;
}

export interface AdminAudit {
  id: number;
  admin_user_id?: number | null;
  admin_nickname?: string | null;
  action: string;
  target: string;
  detail_json: string;
  created_at: string;
}

export interface AdminAuditListResponse {
  items: AdminAudit[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminMetricTimer {
  count: number;
  total_ms: number;
  avg_ms: number;
  max_ms: number;
}

export interface AdminMetrics {
  started_at: string;
  uptime_seconds: number;
  counters: Record<string, number>;
  timers: Record<string, AdminMetricTimer>;
}
