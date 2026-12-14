import type {
  Battle,
  BattleImageGenerationResponse,
  BattleScene,
  CustomBattleScene,
  CustomBattleSceneMutationResponse,
  CustomBattleScenePayload,
  BattleMode,
  BattlePaymentMethod,
  Bounty,
  BountyCancelResponse,
  BountyListResponse,
  BountyMineResponse,
  BountyStatus,
  BountySubmitResponse,
  CraftIngredientSource,
  CraftOperation,
  CraftFailureListResponse,
  CraftResponse,
  DailyContestSubmitResponse,
  DailyContestTodayResponse,
  AdminDailyContestUpdateResponse,
  AdminObjectListResponse,
  AdminObjectUpdatePayload,
  AdminOverview,
  AdminGrantObjectResponse,
  AdminPlayerActionResponse,
  Friend,
  AdminRecipeListResponse,
  AdminRecipe,
  AdminRecipeCreatePayload,
  AdminCodeBatch,
  AdminSpeedrunMainChallengeResponse,
  AdminAuditListResponse,
  AdminMetrics,
  AdminLlmProviderSettings,
  AdminLlmProviderProfileUpdatePayload,
  AdminPlayerListResponse,
  AdminCraftPathResponse,
  AutoObjectCategoryResponse,
  GameObject,
  Loadout,
  LoadoutDeleteResponse,
  LoadoutMember,
  Message,
  ObjectDetail,
  ObjectCategory,
  ObjectPreferences,
  ObjectDestroyResponse,
  ObjectListResponse,
  PlazaDisplayListResponse,
  PlazaStatus,
  SceneLeaderboardResponse,
  SpeedrunBootstrapResponse,
  SpeedrunCraftResponse,
  SpeedrunLeaderboardResponse,
  SpeedrunRecord,
  SpeedrunSubmitResponse,
  User,
  WalletExchangeResponse,
  WalletExchangeTarget,
  WishLampResponse
} from "./types";

const DEFAULT_API_BASE = "/api";
const API_BASE = import.meta.env.VITE_API_BASE_URL || DEFAULT_API_BASE;
export const CRAFT_REQUEST_TIMEOUT_MS = 75_000;
let unauthorizedHandler: (() => void) | null = null;
let recoverableErrorHandler: ((message: string, error: ApiError) => void) | null = null;

export type ApiRequestOptions = {
  signal?: AbortSignal;
  suppressRecoverableError?: boolean;
  timeoutMs?: number;
};

export type ProfileUpdatePayload = {
  nickname?: string;
  craft_category_inheritance_enabled?: boolean;
};

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

export function setRecoverableErrorHandler(handler: ((message: string, error: ApiError) => void) | null): void {
  recoverableErrorHandler = handler;
}

export function isAbortError(error: unknown): boolean {
  return typeof error === "object" && error !== null && "name" in error && error.name === "AbortError";
}

function shouldShowRecoverableError(status: number): boolean {
  return status === 0 || status === 408 || status === 429 || status >= 500;
}

function emitRecoverableError(error: ApiError, options: ApiRequestOptions): void {
  if (!options.suppressRecoverableError && shouldShowRecoverableError(error.status)) {
    recoverableErrorHandler?.(error.message, error);
  }
}

async function request<T>(path: string, init: RequestInit = {}, options: ApiRequestOptions = {}): Promise<T> {
  const externalSignal = options.signal ?? init.signal ?? undefined;
  const timeoutMs = Math.max(0, options.timeoutMs ?? 0);
  const controller = timeoutMs > 0 ? new AbortController() : null;
  let timedOut = false;
  let timeout: ReturnType<typeof globalThis.setTimeout> | undefined;
  const abortFromExternalSignal = () => controller?.abort(externalSignal?.reason);
  if (controller && externalSignal) {
    if (externalSignal.aborted) {
      abortFromExternalSignal();
    } else {
      externalSignal.addEventListener("abort", abortFromExternalSignal, { once: true });
    }
  }
  if (controller) {
    timeout = globalThis.setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);
  }

  try {
    const response = await fetch(`${API_BASE}${path}`, {
      ...init,
      signal: controller?.signal ?? externalSignal,
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...(init.headers ?? {})
      }
    });

    if (!response.ok) {
      if (response.status === 401) {
        unauthorizedHandler?.();
      }
      let message = response.statusText;
      try {
        const body = await response.json();
        message = body.detail ?? body.error ?? message;
      } catch {
        // keep status text
      }
      const error = new ApiError(response.status, message);
      emitRecoverableError(error, options);
      throw error;
    }
    if (response.status === 204) {
      return undefined as T;
    }
    return (await response.json()) as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (timedOut) {
      const apiError = new ApiError(408, "请求等待超时，请稍后重试");
      emitRecoverableError(apiError, options);
      throw apiError;
    }
    if (isAbortError(error)) throw error;
    const apiError = new ApiError(0, "网络连接失败，请稍后重试");
    emitRecoverableError(apiError, options);
    throw apiError;
  } finally {
    if (timeout !== undefined) globalThis.clearTimeout(timeout);
    externalSignal?.removeEventListener("abort", abortFromExternalSignal);
  }
}

export const api = {
  register: (login: string, nickname: string, password: string, options?: ApiRequestOptions) =>
    request<{ user: User }>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ login, nickname, password })
    }, options),
  login: (login: string, password: string, options?: ApiRequestOptions) =>
    request<{ user: User }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ login, password })
    }, options),
  logout: (options?: ApiRequestOptions) => request<{ ok: boolean }>("/auth/logout", { method: "POST" }, options),
  me: (options?: ApiRequestOptions) => request<{ user: User }>("/auth/me", {}, options),
  updateProfile: (payload: string | ProfileUpdatePayload, options?: ApiRequestOptions) =>
    request<{ user: User }>("/auth/profile", {
      method: "PATCH",
      body: JSON.stringify(typeof payload === "string" ? { nickname: payload } : payload)
    }, options),
  changePassword: (old_password: string, new_password: string, options?: ApiRequestOptions) =>
    request<{ ok: boolean }>("/auth/password", {
      method: "PATCH",
      body: JSON.stringify({ old_password, new_password })
    }, options),
  resetObjects: (options?: ApiRequestOptions) =>
    request<{ user: User }>("/auth/reset-objects", {
      method: "POST"
    }, options),
  objects: (params = "", options?: ApiRequestOptions) => request<ObjectListResponse>(`/objects/mine${params}`, {}, options),
  objectDetail: (objectId: number, options?: ApiRequestOptions) => request<ObjectDetail>(`/objects/${objectId}`, {}, options),
  objectCategories: (options?: ApiRequestOptions) => request<ObjectCategory[]>("/object-categories", {}, options),
  createObjectCategory: (name: string, options?: ApiRequestOptions) =>
    request<ObjectCategory>("/object-categories", {
      method: "POST",
      body: JSON.stringify({ name })
    }, options),
  autoClassifyObjectCategory: (name: string, requirement: string, options?: ApiRequestOptions) =>
    request<AutoObjectCategoryResponse>("/object-categories/auto-classify", {
      method: "POST",
      body: JSON.stringify({ name, requirement })
    }, options),
  renameObjectCategory: (categoryId: number, name: string, options?: ApiRequestOptions) =>
    request<ObjectCategory>(`/object-categories/${categoryId}`, {
      method: "PATCH",
      body: JSON.stringify({ name })
    }, options),
  deleteObjectCategory: (categoryId: number, options?: ApiRequestOptions) =>
    request<{ ok: boolean }>(`/object-categories/${categoryId}`, { method: "DELETE" }, options),
  updateObjectCategories: (objectId: number, categoryIds: number[], options?: ApiRequestOptions) =>
    request<GameObject>(`/objects/${objectId}/categories`, {
      method: "PUT",
      body: JSON.stringify({ category_ids: categoryIds })
    }, options),
  objectPreferences: (options?: ApiRequestOptions) => request<ObjectPreferences>("/object-preferences", {}, options),
  updateObjectPreferences: (preferences: Pick<ObjectPreferences, "category_tab_order" | "object_order" | "object_groups">, options?: ApiRequestOptions) =>
    request<ObjectPreferences>("/object-preferences", {
      method: "PUT",
      body: JSON.stringify(preferences)
    }, options),
  destroyObject: (objectId: number, options?: ApiRequestOptions) =>
    request<ObjectDestroyResponse>(`/objects/${objectId}`, { method: "DELETE" }, options),
  wish: (wish: string, options?: ApiRequestOptions) =>
    request<WishLampResponse>("/wishing-lamp/wish", {
      method: "POST",
      body: JSON.stringify({ wish })
    }, options),
  syncPull: (page = 1, pageSize = 200, options?: ApiRequestOptions) => request<{ items: GameObject[]; page: number; page_size: number; total: number; sync_count_today: number }>(`/sync/pull?page=${page}&page_size=${pageSize}`, {}, options),
  craft: (ingredientIds: number[], operation: CraftOperation = "add", options?: ApiRequestOptions) =>
    request<CraftResponse>("/craft", {
      method: "POST",
      body: JSON.stringify({ ingredient_ids: ingredientIds, operation })
    }, { timeoutMs: CRAFT_REQUEST_TIMEOUT_MS, ...options }),
  plazaCraft: (ingredientSources: CraftIngredientSource[], operation: CraftOperation = "add", options?: ApiRequestOptions) =>
    request<CraftResponse>("/craft", {
      method: "POST",
      body: JSON.stringify({ ingredient_sources: ingredientSources, operation })
    }, { timeoutMs: CRAFT_REQUEST_TIMEOUT_MS, ...options }),
  speedrunBootstrap: (options?: ApiRequestOptions) => request<SpeedrunBootstrapResponse>("/speedruns/bootstrap", {}, options),
  speedrunCraft: (
    payload: {
      step_index: number;
      inventory_object_ids: number[];
      previous_step_token?: string | null;
      ingredient_ids: number[];
      operation: CraftOperation;
    },
    options?: ApiRequestOptions
  ) =>
    request<SpeedrunCraftResponse>("/speedruns/craft", {
      method: "POST",
      body: JSON.stringify(payload)
    }, options),
  submitSpeedrun: (result_object_id: number, tokens: string[], options?: ApiRequestOptions) =>
    request<SpeedrunSubmitResponse>("/speedruns/submit", {
      method: "POST",
      body: JSON.stringify({ result_object_id, steps: tokens.map((token) => ({ token })) })
    }, options),
  speedrunLeaderboard: (limit = 10, options?: ApiRequestOptions) =>
    request<SpeedrunLeaderboardResponse>(`/speedruns/leaderboard?limit=${limit}`, {}, options),
  speedrunRecord: (recordId: number, options?: ApiRequestOptions) =>
    request<SpeedrunRecord>(`/speedruns/records/${recordId}`, {}, options),
  craftFailures: (options?: ApiRequestOptions) => request<CraftFailureListResponse>("/craft/failures", {}, options),
  bountyStatus: (options?: ApiRequestOptions) => request<BountyStatus>("/bounties/status", {}, options),
  bounties: (params = "", options?: ApiRequestOptions) => request<BountyListResponse>(`/bounties${params}`, {}, options),
  myBounties: (params = "", options?: ApiRequestOptions) => request<BountyMineResponse>(`/bounties/mine${params}`, {}, options),
  createBounty: (target_names: string[], reward_diamonds: number, options?: ApiRequestOptions) =>
    request<Bounty>("/bounties", {
      method: "POST",
      body: JSON.stringify({ target_names, reward_diamonds })
    }, options),
  submitBounty: (bountyId: number, object_id: number, options?: ApiRequestOptions) =>
    request<BountySubmitResponse>(`/bounties/${bountyId}/submit`, {
      method: "POST",
      body: JSON.stringify({ object_id })
    }, options),
  cancelBounty: (bountyId: number, options?: ApiRequestOptions) =>
    request<BountyCancelResponse>(`/bounties/${bountyId}`, { method: "DELETE" }, options),
  plazaStatus: (options?: ApiRequestOptions) => request<PlazaStatus>("/plaza/status", {}, options),
  plazaDisplays: (params = "", options?: ApiRequestOptions) => request<PlazaDisplayListResponse>(`/plaza/displays${params}`, {}, options),
  setPlazaDisplay: (object_id: number, options?: ApiRequestOptions) =>
    request<PlazaStatus>("/plaza/display", {
      method: "PUT",
      body: JSON.stringify({ object_id })
    }, options),
  clearPlazaDisplay: (options?: ApiRequestOptions) =>
    request<PlazaStatus>("/plaza/display", { method: "DELETE" }, options),
  adminRemovePlazaDisplay: (displayId: number, options?: ApiRequestOptions) =>
    request<{ ok: boolean; removed_display_id: number; user_id: number; object_id: number }>(`/admin/plaza/displays/${displayId}`, {
      method: "DELETE"
    }, options),
  loadouts: (options?: ApiRequestOptions) => request<Loadout[]>("/loadouts", {}, options),
  battleScenes: (options?: ApiRequestOptions) => request<BattleScene[]>("/battle-scenes", {}, options),
  myBattleScenes: (options?: ApiRequestOptions) => request<CustomBattleScene[]>("/battle-scenes/mine", {}, options),
  createCustomBattleScene: (payload: CustomBattleScenePayload, options?: ApiRequestOptions) =>
    request<CustomBattleSceneMutationResponse>("/battle-scenes/custom", {
      method: "POST",
      body: JSON.stringify(payload)
    }, options),
  updateCustomBattleScene: (sceneId: string, payload: CustomBattleScenePayload, options?: ApiRequestOptions) =>
    request<CustomBattleSceneMutationResponse>(`/battle-scenes/custom/${encodeURIComponent(sceneId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }, options),
  archiveCustomBattleScene: (sceneId: string, options?: ApiRequestOptions) =>
    request<CustomBattleSceneMutationResponse>(`/battle-scenes/custom/${encodeURIComponent(sceneId)}/archive`, {
      method: "POST"
    }, options),
  restoreCustomBattleScene: (sceneId: string, options?: ApiRequestOptions) =>
    request<CustomBattleSceneMutationResponse>(`/battle-scenes/custom/${encodeURIComponent(sceneId)}/restore`, {
      method: "POST"
    }, options),
  sceneLeaderboard: (sceneId: string, options?: ApiRequestOptions) =>
    request<SceneLeaderboardResponse>(`/battle-scenes/${encodeURIComponent(sceneId)}/leaderboard`, {}, options),
  saveLoadout: (mode: BattleMode, scene_id: string, members: LoadoutMember[], options?: ApiRequestOptions) =>
    request<Loadout>(`/loadouts/${mode}`, {
      method: "PUT",
      body: JSON.stringify({ scene_id, members })
    }, options),
  deleteLoadout: (mode: BattleMode, sceneId: string, options?: ApiRequestOptions) =>
    request<LoadoutDeleteResponse>(`/loadouts/${mode}/${encodeURIComponent(sceneId)}`, {
      method: "DELETE"
    }, options),
  startBattle: (mode: BattleMode, scene_id: string, options?: ApiRequestOptions) =>
    request<Battle>("/battles/match", {
      method: "POST",
      body: JSON.stringify({ mode, scene_id })
    }, options),
  friendBattle: (friend_id: number, mode: BattleMode, scene_id: string, payment_method: BattlePaymentMethod = "chance", options?: ApiRequestOptions) =>
    request<Battle>("/battles/friend", {
      method: "POST",
      body: JSON.stringify({ friend_id, mode, scene_id, payment_method })
    }, options),
  battles: (options?: ApiRequestOptions) => request<Battle[]>("/battles/mine", {}, options),
  battleDetail: (battleId: number, options?: ApiRequestOptions) => request<Battle>(`/battles/${battleId}`, {}, options),
  generateBattleImage: (battleId: number, request_token: string, style_prompt: string, options?: ApiRequestOptions) =>
    request<BattleImageGenerationResponse>(`/battles/${battleId}/image-generation`, {
      method: "POST",
      body: JSON.stringify({ request_token, style_prompt })
    }, options),
  battleImageGeneration: (battleId: number, options?: ApiRequestOptions) =>
    request<BattleImageGenerationResponse>(`/battles/${battleId}/image-generation`, {}, options),
  adminCustomBattleScenes: (options?: ApiRequestOptions) =>
    request<CustomBattleScene[]>("/admin/battle-scenes/custom", {}, options),
  adminSetCustomBattleSceneStatus: (
    sceneId: number,
    status: "active" | "admin_disabled",
    reason: string,
    options?: ApiRequestOptions
  ) => request<CustomBattleScene>(`/admin/battle-scenes/custom/${sceneId}`, {
    method: "PATCH",
    body: JSON.stringify({ status, reason })
  }, options),
  dailyContestToday: (options?: ApiRequestOptions) =>
    request<DailyContestTodayResponse>("/daily-contest/today", {}, options),
  submitDailyContest: (object_id: number, options?: ApiRequestOptions) =>
    request<DailyContestSubmitResponse>("/daily-contest/submit", {
      method: "POST",
      body: JSON.stringify({ object_id })
    }, options),
  friends: (options?: ApiRequestOptions) => request<Friend[]>("/friends", {}, options),
  searchFriends: (q: string, options?: ApiRequestOptions) => request<Array<{ id: number; nickname: string }>>(`/friends/search?q=${encodeURIComponent(q)}`, {}, options),
  sendFriendRequest: (to_user_id: number, options?: ApiRequestOptions) =>
    request<{ request_id: number }>("/friends/requests", {
      method: "POST",
      body: JSON.stringify({ to_user_id })
    }, options),
  incomingRequests: (options?: ApiRequestOptions) => request<Array<{ id: number; from_user_id: number; from_nickname: string }>>("/friends/requests", {}, options),
  acceptFriend: (request_id: number, options?: ApiRequestOptions) =>
    request<{ ok: boolean }>("/friends/requests/accept", {
      method: "POST",
      body: JSON.stringify({ request_id })
    }, options),
  rejectFriend: (request_id: number, options?: ApiRequestOptions) =>
    request<{ ok: boolean }>("/friends/requests/reject", {
      method: "POST",
      body: JSON.stringify({ request_id })
    }, options),
  deleteFriend: (friend_id: number, options?: ApiRequestOptions) =>
    request<{ ok: boolean }>(`/friends/${friend_id}`, { method: "DELETE" }, options),
  messages: (options?: ApiRequestOptions) => request<Message[]>("/messages", {}, options),
  markMessageRead: (messageId: number, options?: ApiRequestOptions) => request<{ ok: boolean }>(`/messages/${messageId}/read`, { method: "POST" }, options),
  redeem: (code: string, options?: ApiRequestOptions) =>
    request<{ reward_diamonds: number; diamonds: number; stamina: number; permanent_stamina: number; battle_chances: number }>("/codes/redeem", {
      method: "POST",
      body: JSON.stringify({ code })
    }, options),
  exchangeWallet: (target: WalletExchangeTarget, amount: number, options?: ApiRequestOptions) =>
    request<WalletExchangeResponse>("/wallet/exchange", {
      method: "POST",
      body: JSON.stringify({ target, amount })
    }, options),
  createCodes: (batch: string, count: number, reward_diamonds: number, note?: string, options?: ApiRequestOptions) =>
    request<{ batch: string; codes: string[] }>("/admin/codes/batches", {
      method: "POST",
      body: JSON.stringify({ batch, count, reward_diamonds, note })
    }, options),
  adminCodeBatches: (options?: ApiRequestOptions) => request<AdminCodeBatch[]>("/admin/codes/batches", {}, options),
  adminOverview: (options?: ApiRequestOptions) => request<AdminOverview>("/admin/overview", {}, options),
  adminRecipes: (params = "", options?: ApiRequestOptions) => request<AdminRecipeListResponse>(`/admin/recipes${params}`, {}, options),
  adminCreateRecipe: (payload: AdminRecipeCreatePayload, options?: ApiRequestOptions) =>
    request<AdminRecipe>(`/admin/recipes`, {
      method: "POST",
      body: JSON.stringify(payload)
    }, options),
  adminUpdateRecipe: (recipeId: number, payload: { result_object_id?: number | null; failed?: boolean; failure_reason?: string | null }, options?: ApiRequestOptions) =>
    request<AdminRecipe>(`/admin/recipes/${recipeId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }, options),
  adminFailRecipe: (recipeId: number, failure_reason: string, options?: ApiRequestOptions) =>
    request<AdminRecipe>(`/admin/recipes/${recipeId}`, {
      method: "PATCH",
      body: JSON.stringify({ failed: true, failure_reason })
    }, options),
  adminRegenerateRecipe: (recipeId: number, options?: ApiRequestOptions) =>
    request<{ recipe: AdminRecipe; first_discovery: boolean }>(`/admin/recipes/${recipeId}/regenerate`, {
      method: "POST"
    }, options),
  adminUpdateObject: (
    objectId: number,
    payload: AdminObjectUpdatePayload,
    options?: ApiRequestOptions
  ) =>
    request<GameObject>(`/admin/objects/${objectId}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }, options),
  adminUpdateDailyContest: (
    payload: { title: string; description: string; judging_goal: string; constraints: string[] },
    options?: ApiRequestOptions
  ) =>
    request<AdminDailyContestUpdateResponse>("/admin/daily-contest/today", {
      method: "PATCH",
      body: JSON.stringify(payload)
    }, options),
  adminSpeedrunMainChallenge: (options?: ApiRequestOptions) =>
    request<AdminSpeedrunMainChallengeResponse>("/admin/speedruns/main-challenge", {}, options),
  adminUpdateSpeedrunMainChallenge: (object_id: number, options?: ApiRequestOptions) =>
    request<AdminSpeedrunMainChallengeResponse>("/admin/speedruns/main-challenge", {
      method: "PATCH",
      body: JSON.stringify({ object_id })
    }, options),
  adminPlayers: (params = "", options?: ApiRequestOptions) => request<AdminPlayerListResponse>(`/admin/players${params}`, {}, options),
  adminObjects: (params = "", options?: ApiRequestOptions) => request<AdminObjectListResponse>(`/admin/objects${params}`, {}, options),
  adminCraftPath: (objectId: number, options?: ApiRequestOptions) =>
    request<AdminCraftPathResponse>(`/admin/objects/${objectId}/craft-path`, {}, options),
  adminAddPlayerDiamonds: (userId: number, amount: number, note?: string, options?: ApiRequestOptions) =>
    request<AdminPlayerActionResponse>(`/admin/players/${userId}/diamonds`, {
      method: "POST",
      body: JSON.stringify({ amount, note })
    }, options),
  adminAddPlayerWishPoints: (userId: number, amount: number, note?: string, options?: ApiRequestOptions) =>
    request<AdminPlayerActionResponse>(`/admin/players/${userId}/wish-points`, {
      method: "POST",
      body: JSON.stringify({ amount, note })
    }, options),
  adminGrantPlayerObject: (userId: number, object_id: number, note?: string, options?: ApiRequestOptions) =>
    request<AdminGrantObjectResponse>(`/admin/players/${userId}/objects`, {
      method: "POST",
      body: JSON.stringify({ object_id, note })
    }, options),
  adminSetPlayerBan: (userId: number, is_banned: boolean, note?: string, options?: ApiRequestOptions) =>
    request<AdminPlayerActionResponse>(`/admin/players/${userId}/ban`, {
      method: "PATCH",
      body: JSON.stringify({ is_banned, note })
    }, options),
  adminUpdatePlayerNickname: (userId: number, nickname: string, options?: ApiRequestOptions) =>
    request<AdminPlayerActionResponse>(`/admin/players/${userId}/nickname`, {
      method: "PATCH",
      body: JSON.stringify({ nickname })
    }, options),
  adminResetPlayerPassword: (userId: number, new_password: string, options?: ApiRequestOptions) =>
    request<AdminPlayerActionResponse>(`/admin/players/${userId}/password/reset`, {
      method: "POST",
      body: JSON.stringify({ new_password })
    }, options),
  adminAudits: (params = "", options?: ApiRequestOptions) => request<AdminAuditListResponse>(`/admin/audits${params}`, {}, options),
  adminMetrics: (options?: ApiRequestOptions) => request<AdminMetrics>("/admin/metrics", {}, options),
  adminLlmProvider: (options?: ApiRequestOptions) =>
    request<AdminLlmProviderSettings>("/admin/llm-provider", {}, options),
  adminUpdateLlmProvider: (provider: "deepseek" | "qwen" | "zhipu", options?: ApiRequestOptions) =>
    request<AdminLlmProviderSettings>("/admin/llm-provider", {
      method: "PATCH",
      body: JSON.stringify({ provider })
    }, options),
  adminUpdateLlmProviderProfile: (
    provider: "deepseek" | "qwen" | "zhipu",
    payload: AdminLlmProviderProfileUpdatePayload,
    options?: ApiRequestOptions
  ) =>
    request<AdminLlmProviderSettings>(`/admin/llm-provider/${provider}/profile`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }, options)
};
