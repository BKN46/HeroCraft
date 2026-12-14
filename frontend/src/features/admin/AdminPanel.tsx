import {
  Ban,
  CalendarDays,
  LayoutDashboard,
  Library,
  LineChart,
  RefreshCcw,
  RotateCcw,
  Save,
  Search,
  Settings2,
  ShieldCheck,
  Trash2,
  Users
} from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { api } from "../../api";
import { objectBanLabel } from "../../gameRules";
import {
  ADMIN_PAGE_SIZE,
  EmptyState,
  LoadingState,
  craftOperationSymbol,
  errorText,
  formatDuration,
  formatMs,
  typeLabels
} from "../../shared/common";
import type {
  AdminAudit,
  AdminCraftPathResponse,
  AdminMetrics,
  AdminLlmProviderOption,
  AdminLlmProviderSettings,
  AdminObjectUpdatePayload,
  AdminOverview,
  AdminPlayer,
  AdminRecipe,
  CustomBattleScene,
  GameObject,
  ObjectSource,
  ObjectType,
  SpeedrunMainChallenge
} from "../../types";

const objectTypes: ObjectType[] = ["element", "item", "equipment", "creature", "concept"];
const objectBackgrounds = ["现实", "历史", "幻想", "神话"];
const objectSourceLabels: Record<ObjectSource, string> = {
  system: "系统",
  llm: "LLM",
  easter_egg: "彩蛋"
};

type AdminTab = "overview" | "content" | "operations" | "scenes" | "players";
type CustomSceneStatusFilter = "all" | CustomBattleScene["status"];

type LlmProviderEditorState = {
  provider: AdminLlmProviderOption["name"];
  label: string;
  model: string;
  requestParametersText: string;
  diamondsPerMillionTokens: string;
};

const adminTabs = [
  { id: "overview", label: "总览", icon: LayoutDashboard },
  { id: "content", label: "内容", icon: Library },
  { id: "operations", label: "运营", icon: CalendarDays },
  { id: "scenes", label: "场景审核", icon: ShieldCheck },
  { id: "players", label: "玩家", icon: Users }
] as const;

export function filterAdminCustomScenes(
  scenes: CustomBattleScene[],
  status: CustomSceneStatusFilter,
  query: string
): CustomBattleScene[] {
  const term = query.trim().toLowerCase();
  return scenes.filter((scene) => {
    if (status !== "all" && scene.status !== status) return false;
    if (!term) return true;
    return [scene.title, scene.creator_nickname ?? "", scene.id]
      .some((value) => value.toLowerCase().includes(term));
  });
}

type ObjectEditorState = {
  id: number;
  name: string;
  emoji: string;
  type: ObjectType;
  description: string;
  character_summary: string;
  background: string;
  specialty: string;
  weakness: string;
  is_banned: boolean;
  ban_reason: string;
};

function objectEditorFromObject(object: GameObject): ObjectEditorState {
  return {
    id: object.id,
    name: object.name,
    emoji: object.emoji,
    type: object.type,
    description: object.description ?? "",
    character_summary: object.character_summary ?? "",
    background: object.background ?? "",
    specialty: object.specialty ?? "",
    weakness: object.weakness ?? "",
    is_banned: object.is_banned,
    ban_reason: object.ban_reason ?? ""
  };
}

function objectUpdatePayload(form: ObjectEditorState): AdminObjectUpdatePayload {
  const needsBattleFields = form.type === "equipment" || form.type === "creature";
  return {
    name: form.name.trim(),
    emoji: form.emoji.trim(),
    type: form.type,
    description: form.description.trim() || null,
    character_summary: form.type === "creature" ? form.character_summary.trim() || null : null,
    background: needsBattleFields ? form.background || null : null,
    specialty: needsBattleFields ? form.specialty.trim() || null : null,
    weakness: needsBattleFields ? form.weakness.trim() || null : null,
    is_banned: form.is_banned,
    ban_reason: form.is_banned ? form.ban_reason.trim() || null : null
  };
}

function customSceneStatusLabel(status: CustomBattleScene["status"]) {
  if (status === "active") return "公开中";
  if (status === "archived") return "已归档";
  return "管理员下架";
}

function llmProviderEditorFromOption(option: AdminLlmProviderOption): LlmProviderEditorState {
  return {
    provider: option.name,
    label: option.label,
    model: option.model,
    requestParametersText: JSON.stringify(option.request_parameters, null, 2),
    diamondsPerMillionTokens: String(option.diamonds_per_million_tokens)
  };
}

export function AdminPanel({ onToast }: { onToast: (message: string) => void }) {
  const [activeTab, setActiveTab] = useState<AdminTab>("overview");
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("all");
  const [dailyTitle, setDailyTitle] = useState("");
  const [dailyDescription, setDailyDescription] = useState("");
  const [dailyGoal, setDailyGoal] = useState("");
  const [dailyConstraints, setDailyConstraints] = useState("");
  const [speedrunMainChallenge, setSpeedrunMainChallenge] = useState<SpeedrunMainChallenge | null>(null);
  const [speedrunMainChallengeInput, setSpeedrunMainChallengeInput] = useState("");
  const [customBattleScenes, setCustomBattleScenes] = useState<CustomBattleScene[]>([]);
  const [customSceneStatusFilter, setCustomSceneStatusFilter] = useState<CustomSceneStatusFilter>("all");
  const [customSceneQuery, setCustomSceneQuery] = useState("");
  const [recipes, setRecipes] = useState<AdminRecipe[]>([]);
  const [recipeTotal, setRecipeTotal] = useState(0);
  const [recipePage, setRecipePage] = useState(0);
  const [recipeSearched, setRecipeSearched] = useState(false);
  const [objectQuery, setObjectQuery] = useState("");
  const [objectType, setObjectType] = useState<ObjectType | "all">("all");
  const [objects, setObjects] = useState<GameObject[]>([]);
  const [objectTotal, setObjectTotal] = useState(0);
  const [objectPage, setObjectPage] = useState(0);
  const [objectsSearched, setObjectsSearched] = useState(false);
  const [objectEditor, setObjectEditor] = useState<ObjectEditorState | null>(null);
  const [playerQuery, setPlayerQuery] = useState("");
  const [players, setPlayers] = useState<AdminPlayer[]>([]);
  const [playerTotal, setPlayerTotal] = useState(0);
  const [playerPage, setPlayerPage] = useState(0);
  const [playersSearched, setPlayersSearched] = useState(false);
  const [audits, setAudits] = useState<AdminAudit[]>([]);
  const [metrics, setMetrics] = useState<AdminMetrics | null>(null);
  const [llmProviderSettings, setLlmProviderSettings] = useState<AdminLlmProviderSettings | null>(null);
  const [llmProviderEditor, setLlmProviderEditor] = useState<LlmProviderEditorState | null>(null);
  const [overviewLoading, setOverviewLoading] = useState(false);
  const [recipesLoading, setRecipesLoading] = useState(false);
  const [objectsLoading, setObjectsLoading] = useState(false);
  const [objectSaving, setObjectSaving] = useState(false);
  const [playersLoading, setPlayersLoading] = useState(false);
  const [auditsLoading, setAuditsLoading] = useState(false);
  const [metricsLoading, setMetricsLoading] = useState(false);
  const [llmProviderLoading, setLlmProviderLoading] = useState(false);
  const [llmProviderSaving, setLlmProviderSaving] = useState(false);
  const [dailyLoading, setDailyLoading] = useState(false);
  const [dailySaving, setDailySaving] = useState(false);
  const [speedrunChallengeLoading, setSpeedrunChallengeLoading] = useState(false);
  const [speedrunChallengeSaving, setSpeedrunChallengeSaving] = useState(false);
  const [customScenesLoading, setCustomScenesLoading] = useState(false);
  const [customSceneAction, setCustomSceneAction] = useState("");
  const [playerAction, setPlayerAction] = useState<string>("");
  const [objectAction, setObjectAction] = useState<string>("");
  const [diamondInputs, setDiamondInputs] = useState<Record<number, string>>({});
  const [wishPointInputs, setWishPointInputs] = useState<Record<number, string>>({});
  const [passwordInputs, setPasswordInputs] = useState<Record<number, string>>({});
  const [nicknameInputs, setNicknameInputs] = useState<Record<number, string>>({});
  const [grantObjectInputs, setGrantObjectInputs] = useState<Record<number, string>>({});
  const [grantObjectNotes, setGrantObjectNotes] = useState<Record<number, string>>({});
  const [newRecipeOperation, setNewRecipeOperation] = useState<"add" | "subtract">("add");
  const [newRecipeAId, setNewRecipeAId] = useState("");
  const [newRecipeBId, setNewRecipeBId] = useState("");
  const [newRecipeResultId, setNewRecipeResultId] = useState("");
  const [newRecipeFailed, setNewRecipeFailed] = useState(false);
  const [newRecipeFailureReason, setNewRecipeFailureReason] = useState("管理员手动标记失败");
  const [recipeResultInputs, setRecipeResultInputs] = useState<Record<number, string>>({});
  const [recipeFailureInputs, setRecipeFailureInputs] = useState<Record<number, string>>({});
  const [recipeAction, setRecipeAction] = useState("");
  const [recipeCreating, setRecipeCreating] = useState(false);
  const [craftPathObjectId, setCraftPathObjectId] = useState("");
  const [craftPathResult, setCraftPathResult] = useState<AdminCraftPathResponse | null>(null);
  const [craftPathLoading, setCraftPathLoading] = useState(false);

  async function loadOverview() {
    setOverviewLoading(true);
    try {
      setOverview(await api.adminOverview());
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setOverviewLoading(false);
    }
  }

  async function loadRecipes(page = recipePage) {
    const term = q.trim();
    if (!term) {
      setRecipeSearched(false);
      setRecipes([]);
      setRecipeTotal(0);
      setRecipePage(0);
      return;
    }
    setRecipesLoading(true);
    setRecipeSearched(true);
    try {
      const params = new URLSearchParams();
      params.set("q", term);
      params.set("status", status);
      params.set("limit", String(ADMIN_PAGE_SIZE));
      params.set("offset", String(page * ADMIN_PAGE_SIZE));
      const response = await api.adminRecipes(`?${params.toString()}`);
      setRecipes(response.items);
      setRecipeTotal(response.total);
      setRecipePage(Math.floor(response.offset / response.limit));
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setRecipesLoading(false);
    }
  }

  async function loadObjects(page = objectPage) {
    const term = objectQuery.trim();
    if (!term) {
      setObjectsSearched(false);
      setObjects([]);
      setObjectTotal(0);
      setObjectPage(0);
      setObjectEditor(null);
      return;
    }
    setObjectsLoading(true);
    setObjectsSearched(true);
    try {
      const params = new URLSearchParams();
      params.set("q", term);
      if (objectType !== "all") params.set("type", objectType);
      params.set("limit", String(ADMIN_PAGE_SIZE));
      params.set("offset", String(page * ADMIN_PAGE_SIZE));
      const response = await api.adminObjects(`?${params.toString()}`);
      setObjects(response.items);
      setObjectTotal(response.total);
      setObjectPage(Math.floor(response.offset / response.limit));
      setObjectEditor((current) => {
        if (!current) return current;
        const next = response.items.find((item) => item.id === current.id);
        return next ? objectEditorFromObject(next) : current;
      });
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setObjectsLoading(false);
    }
  }

  async function loadPlayers(page = playerPage) {
    const term = playerQuery.trim();
    if (!term) {
      setPlayersSearched(false);
      setPlayers([]);
      setPlayerTotal(0);
      setPlayerPage(0);
      return;
    }
    setPlayersLoading(true);
    setPlayersSearched(true);
    try {
      const params = new URLSearchParams();
      params.set("q", term);
      params.set("limit", String(ADMIN_PAGE_SIZE));
      params.set("offset", String(page * ADMIN_PAGE_SIZE));
      const response = await api.adminPlayers(`?${params.toString()}`);
      setPlayers(response.items);
      setPlayerTotal(response.total);
      setPlayerPage(Math.floor(response.offset / response.limit));
      setNicknameInputs((items) => ({
        ...items,
        ...Object.fromEntries(response.items.map((player) => [player.id, items[player.id] ?? player.nickname]))
      }));
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setPlayersLoading(false);
    }
  }

  useEffect(() => {
    loadOverview();
    loadAudits();
    loadMetrics();
    loadLlmProvider();
    loadDailyContest();
    loadSpeedrunMainChallenge();
    loadCustomBattleScenes();
  }, []);

  useEffect(() => {
    if (recipeSearched && q.trim()) void loadRecipes(0);
  }, [status]);

  useEffect(() => {
    if (objectsSearched && objectQuery.trim()) void loadObjects(0);
  }, [objectType]);

  function clearRecipeSearch() {
    setQ("");
    setRecipeSearched(false);
    setRecipes([]);
    setRecipeTotal(0);
    setRecipePage(0);
  }

  function clearObjectSearch() {
    setObjectQuery("");
    setObjectsSearched(false);
    setObjects([]);
    setObjectTotal(0);
    setObjectPage(0);
    setObjectEditor(null);
  }

  function clearPlayerSearch() {
    setPlayerQuery("");
    setPlayersSearched(false);
    setPlayers([]);
    setPlayerTotal(0);
    setPlayerPage(0);
  }

  function updatePlayerRow(nextPlayer: AdminPlayer) {
    setPlayers((items) => items.map((item) => (item.id === nextPlayer.id ? nextPlayer : item)));
    setNicknameInputs((items) => ({ ...items, [nextPlayer.id]: nextPlayer.nickname }));
  }

  function updateObjectEverywhere(nextObject: GameObject) {
    setObjects((items) => items.map((item) => (item.id === nextObject.id ? nextObject : item)));
    setObjectEditor((current) => (current?.id === nextObject.id ? objectEditorFromObject(nextObject) : current));
    setRecipes((items) =>
      items.map((recipe) => ({
        ...recipe,
        ingredient_a: recipe.ingredient_a.id === nextObject.id ? nextObject : recipe.ingredient_a,
        ingredient_b: recipe.ingredient_b.id === nextObject.id ? nextObject : recipe.ingredient_b,
        result: recipe.result?.id === nextObject.id ? nextObject : recipe.result
      }))
    );
  }

  function updateRecipeRow(nextRecipe: AdminRecipe) {
    setRecipes((items) => items.map((item) => (item.id === nextRecipe.id ? nextRecipe : item)));
    setRecipeResultInputs((items) => ({
      ...items,
      [nextRecipe.id]: nextRecipe.result?.id ? String(nextRecipe.result.id) : items[nextRecipe.id] ?? ""
    }));
    setRecipeFailureInputs((items) => ({
      ...items,
      [nextRecipe.id]: nextRecipe.failure_reason ?? items[nextRecipe.id] ?? "管理员手动标记失败"
    }));
  }

  function parsePositiveInteger(value: string, label: string): number | null {
    const parsed = Number(value);
    if (!Number.isInteger(parsed) || parsed <= 0) {
      onToast(`请输入正确的${label}`);
      return null;
    }
    return parsed;
  }

  async function loadCraftPath(event: FormEvent) {
    event.preventDefault();
    const objectId = parsePositiveInteger(craftPathObjectId, "对象 ID");
    if (objectId === null) return;
    setCraftPathLoading(true);
    setCraftPathResult(null);
    try {
      setCraftPathResult(await api.adminCraftPath(objectId));
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setCraftPathLoading(false);
    }
  }

  async function addPlayerDiamonds(player: AdminPlayer) {
    const amount = Number(diamondInputs[player.id] || "0");
    if (!Number.isInteger(amount) || amount <= 0) {
      onToast("请输入正整数钻石数量");
      return;
    }
    setPlayerAction(`diamonds:${player.id}`);
    try {
      const response = await api.adminAddPlayerDiamonds(player.id, amount);
      updatePlayerRow(response.player);
      setDiamondInputs((items) => ({ ...items, [player.id]: "" }));
      await loadAudits();
      onToast(`已给 ${player.nickname} 增加 ${amount} 钻石`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setPlayerAction("");
    }
  }

  async function addPlayerWishPoints(player: AdminPlayer) {
    const amount = Number(wishPointInputs[player.id] || "0");
    if (!Number.isInteger(amount) || amount <= 0) {
      onToast("请输入正整数许愿值数量");
      return;
    }
    setPlayerAction(`wish-points:${player.id}`);
    try {
      const response = await api.adminAddPlayerWishPoints(player.id, amount);
      updatePlayerRow(response.player);
      setWishPointInputs((items) => ({ ...items, [player.id]: "" }));
      await loadAudits();
      onToast(`已给 ${player.nickname} 增加 ${amount} 许愿值`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setPlayerAction("");
    }
  }

  async function resetPlayerPassword(player: AdminPlayer) {
    const newPassword = passwordInputs[player.id] ?? "";
    if (newPassword.length < 8) {
      onToast("新密码至少 8 位");
      return;
    }
    if (!window.confirm(`确认重置 ${player.nickname} 的密码？`)) return;
    setPlayerAction(`password:${player.id}`);
    try {
      const response = await api.adminResetPlayerPassword(player.id, newPassword);
      updatePlayerRow(response.player);
      setPasswordInputs((items) => ({ ...items, [player.id]: "" }));
      await loadAudits();
      onToast(`已重置 ${player.nickname} 的密码`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setPlayerAction("");
    }
  }

  async function setPlayerBan(player: AdminPlayer, banned: boolean) {
    let note: string | undefined;
    if (banned) {
      const input = window.prompt(`封禁 ${player.nickname} 的备注`, "");
      if (input === null) return;
      note = input.trim() || undefined;
    } else if (!window.confirm(`确认解封 ${player.nickname}？`)) {
      return;
    }
    setPlayerAction(`ban:${player.id}`);
    try {
      const response = await api.adminSetPlayerBan(player.id, banned, note);
      updatePlayerRow(response.player);
      await Promise.all([loadAudits(), loadOverview()]);
      onToast(`${player.nickname} 已${banned ? "封禁" : "解封"}`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setPlayerAction("");
    }
  }

  async function updatePlayerNickname(player: AdminPlayer) {
    const nickname = (nicknameInputs[player.id] ?? "").trim();
    if (!nickname) {
      onToast("请输入昵称");
      return;
    }
    setPlayerAction(`nickname:${player.id}`);
    try {
      const response = await api.adminUpdatePlayerNickname(player.id, nickname);
      updatePlayerRow(response.player);
      await loadAudits();
      onToast(`已修改 ${player.login} 的昵称`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setPlayerAction("");
    }
  }

  async function grantPlayerObject(player: AdminPlayer) {
    const objectId = parsePositiveInteger(grantObjectInputs[player.id] ?? "", "对象 ID");
    if (objectId === null) return;
    const note = (grantObjectNotes[player.id] ?? "").trim() || undefined;
    setPlayerAction(`object:${player.id}`);
    try {
      const response = await api.adminGrantPlayerObject(player.id, objectId, note);
      updatePlayerRow(response.player);
      setGrantObjectInputs((items) => ({ ...items, [player.id]: "" }));
      setGrantObjectNotes((items) => ({ ...items, [player.id]: "" }));
      await loadAudits();
      onToast(`${response.granted ? "已发放" : "玩家已拥有"} ${response.object.name}`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setPlayerAction("");
    }
  }

  async function setObjectBan(object: GameObject, banned: boolean) {
    let reason: string | null = object.ban_reason ?? null;
    if (banned) {
      const input = window.prompt(`封禁 ${object.name} 的原因`, object.ban_reason ?? "");
      if (input === null) return;
      reason = input.trim() || null;
    } else if (!window.confirm(`确认解封 ${object.name}？`)) {
      return;
    }
    setObjectAction(`ban:${object.id}`);
    try {
      const updated = await api.adminUpdateObject(object.id, { is_banned: banned, ban_reason: reason });
      updateObjectEverywhere(updated);
      await Promise.all([loadAudits(), loadOverview()]);
      onToast(`${object.name} 已${banned ? "封禁" : "解封"}`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setObjectAction("");
    }
  }

  async function saveObject(event: FormEvent) {
    event.preventDefault();
    if (!objectEditor) return;
    if ((objectEditor.type === "equipment" || objectEditor.type === "creature") && !objectEditor.background) {
      onToast("装备和生物必须选择背景");
      return;
    }
    setObjectSaving(true);
    try {
      const updated = await api.adminUpdateObject(objectEditor.id, objectUpdatePayload(objectEditor));
      updateObjectEverywhere(updated);
      await Promise.all([loadAudits(), loadOverview()]);
      onToast(`已更新 ${updated.name}`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setObjectSaving(false);
    }
  }

  async function createRecipe(event: FormEvent) {
    event.preventDefault();
    const ingredientAId = parsePositiveInteger(newRecipeAId, "材料 A ID");
    const ingredientBId = parsePositiveInteger(newRecipeBId, "材料 B ID");
    if (ingredientAId === null || ingredientBId === null) return;
    const resultObjectId = newRecipeFailed ? null : parsePositiveInteger(newRecipeResultId, "产物对象 ID");
    if (!newRecipeFailed && resultObjectId === null) return;
    setRecipeCreating(true);
    try {
      const recipe = await api.adminCreateRecipe({
        operation: newRecipeOperation,
        ingredient_a_id: ingredientAId,
        ingredient_b_id: ingredientBId,
        result_object_id: resultObjectId,
        failed: newRecipeFailed,
        failure_reason: newRecipeFailed ? newRecipeFailureReason.trim() || "管理员手动标记失败" : null
      });
      setRecipes((items) => [recipe, ...items]);
      setRecipeTotal((total) => total + 1);
      setRecipeSearched(true);
      setNewRecipeAId("");
      setNewRecipeBId("");
      setNewRecipeResultId("");
      await Promise.all([loadAudits(), loadOverview()]);
      onToast("已新增配方");
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setRecipeCreating(false);
    }
  }

  async function setRecipeResult(recipe: AdminRecipe) {
    const resultObjectId = parsePositiveInteger(recipeResultInputs[recipe.id] ?? "", "产物对象 ID");
    if (resultObjectId === null) return;
    setRecipeAction(`result:${recipe.id}`);
    try {
      const updated = await api.adminUpdateRecipe(recipe.id, { result_object_id: resultObjectId });
      updateRecipeRow(updated);
      await loadAudits();
      onToast("已更新配方产物");
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setRecipeAction("");
    }
  }

  async function setRecipeFailure(recipe: AdminRecipe) {
    const failureReason = (recipeFailureInputs[recipe.id] ?? "管理员手动标记失败").trim() || "管理员手动标记失败";
    setRecipeAction(`fail:${recipe.id}`);
    try {
      const updated = await api.adminUpdateRecipe(recipe.id, { failed: true, failure_reason: failureReason });
      updateRecipeRow(updated);
      await loadAudits();
      onToast("已标记配方失败");
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setRecipeAction("");
    }
  }

  async function regenerateRecipe(recipe: AdminRecipe) {
    if (!window.confirm("确认重新调用 LLM/mock 生成这个配方？")) return;
    setRecipeAction(`regenerate:${recipe.id}`);
    try {
      const response = await api.adminRegenerateRecipe(recipe.id);
      updateRecipeRow(response.recipe);
      await loadAudits();
      onToast("已重新生成配方");
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setRecipeAction("");
    }
  }

  async function loadAudits() {
    setAuditsLoading(true);
    try {
      const response = await api.adminAudits();
      setAudits(response.items);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setAuditsLoading(false);
    }
  }

  async function loadMetrics() {
    setMetricsLoading(true);
    try {
      setMetrics(await api.adminMetrics());
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setMetricsLoading(false);
    }
  }

  async function loadLlmProvider() {
    setLlmProviderLoading(true);
    try {
      setLlmProviderSettings(await api.adminLlmProvider());
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setLlmProviderLoading(false);
    }
  }

  async function switchLlmProvider(provider: "deepseek" | "qwen" | "zhipu") {
    if (provider === llmProviderSettings?.active_provider) return;
    setLlmProviderSaving(true);
    try {
      const updated = await api.adminUpdateLlmProvider(provider);
      setLlmProviderSettings(updated);
      await loadAudits();
      const selected = updated.options.find((option) => option.name === updated.active_provider);
      onToast(`AI 服务已切换为 ${selected?.label ?? updated.active_provider}`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setLlmProviderSaving(false);
    }
  }

  async function saveLlmProviderProfile(event: FormEvent) {
    event.preventDefault();
    if (!llmProviderEditor) return;

    let requestParameters: Record<string, unknown>;
    try {
      const parsed: unknown = JSON.parse(llmProviderEditor.requestParametersText.trim() || "{}");
      if (parsed === null || Array.isArray(parsed) || typeof parsed !== "object") {
        throw new Error("not an object");
      }
      requestParameters = parsed as Record<string, unknown>;
    } catch {
      onToast("调用参数必须是有效的 JSON 对象");
      return;
    }

    const diamondsPerMillionTokens = Number(llmProviderEditor.diamondsPerMillionTokens);
    if (!Number.isInteger(diamondsPerMillionTokens) || diamondsPerMillionTokens < 0 || diamondsPerMillionTokens > 1_000_000) {
      onToast("每百万 token 钻石比例必须是 0 到 1000000 的整数");
      return;
    }

    setLlmProviderSaving(true);
    try {
      const updated = await api.adminUpdateLlmProviderProfile(llmProviderEditor.provider, {
        model: llmProviderEditor.model.trim(),
        request_parameters: requestParameters,
        diamonds_per_million_tokens: diamondsPerMillionTokens
      });
      setLlmProviderSettings(updated);
      setLlmProviderEditor(null);
      await loadAudits();
      onToast(`${llmProviderEditor.label} 配置已保存`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setLlmProviderSaving(false);
    }
  }

  async function loadDailyContest() {
    setDailyLoading(true);
    try {
      const response = await api.dailyContestToday();
      setDailyTitle(response.contest.title);
      setDailyDescription(response.contest.description);
      setDailyGoal(response.contest.judging_goal);
      setDailyConstraints(response.contest.constraints.join("\n"));
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setDailyLoading(false);
    }
  }

  async function loadSpeedrunMainChallenge() {
    setSpeedrunChallengeLoading(true);
    try {
      const response = await api.adminSpeedrunMainChallenge();
      setSpeedrunMainChallenge(response.main_challenge);
      setSpeedrunMainChallengeInput(response.main_challenge.object_id ? String(response.main_challenge.object_id) : "");
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setSpeedrunChallengeLoading(false);
    }
  }

  async function loadCustomBattleScenes() {
    setCustomScenesLoading(true);
    try {
      setCustomBattleScenes(await api.adminCustomBattleScenes());
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setCustomScenesLoading(false);
    }
  }

  async function setCustomBattleSceneStatus(scene: CustomBattleScene, status: "active" | "admin_disabled") {
    const reason = window.prompt(
      status === "admin_disabled" ? `填写下架“${scene.title}”的原因` : `填写恢复“${scene.title}”的原因`,
      ""
    );
    if (reason === null) return;
    if (!reason.trim()) {
      onToast("必须填写操作原因");
      return;
    }
    const sceneId = Number(scene.id.replace("custom-", ""));
    if (!Number.isInteger(sceneId) || sceneId <= 0) {
      onToast("场景 ID 无效");
      return;
    }
    setCustomSceneAction(`${status}:${scene.id}`);
    try {
      const updated = await api.adminSetCustomBattleSceneStatus(sceneId, status, reason.trim());
      setCustomBattleScenes((items) => items.map((item) => item.id === updated.id ? updated : item));
      await loadAudits();
      onToast(status === "admin_disabled" ? "场景已强制下架" : "场景已恢复公开");
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setCustomSceneAction("");
    }
  }

  async function saveSpeedrunMainChallenge(event: FormEvent) {
    event.preventDefault();
    const objectId = parsePositiveInteger(speedrunMainChallengeInput, "主挑战对象 ID");
    if (objectId === null) return;
    setSpeedrunChallengeSaving(true);
    try {
      const response = await api.adminUpdateSpeedrunMainChallenge(objectId);
      setSpeedrunMainChallenge(response.main_challenge);
      setSpeedrunMainChallengeInput(response.main_challenge.object_id ? String(response.main_challenge.object_id) : "");
      await loadAudits();
      onToast("竞速主挑战已更新");
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setSpeedrunChallengeSaving(false);
    }
  }

  async function saveDailyContest(event: FormEvent) {
    event.preventDefault();
    const constraints = dailyConstraints
      .split("\n")
      .map((item) => item.trim())
      .filter(Boolean);
    if (constraints.length < 2 || constraints.length > 4) {
      onToast("限制条件需要 2 到 4 条");
      return;
    }
    setDailySaving(true);
    try {
      const response = await api.adminUpdateDailyContest({
        title: dailyTitle.trim(),
        description: dailyDescription.trim(),
        judging_goal: dailyGoal.trim(),
        constraints
      });
      setDailyTitle(response.contest.title);
      setDailyDescription(response.contest.description);
      setDailyGoal(response.contest.judging_goal);
      setDailyConstraints(response.contest.constraints.join("\n"));
      await loadAudits();
      onToast(`日赛主题已更新，已清空 ${response.cleared_submissions} 条提交`);
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setDailySaving(false);
    }
  }

  const recipePageCount = Math.max(1, Math.ceil(recipeTotal / ADMIN_PAGE_SIZE));
  const objectPageCount = Math.max(1, Math.ceil(objectTotal / ADMIN_PAGE_SIZE));
  const playerPageCount = Math.max(1, Math.ceil(playerTotal / ADMIN_PAGE_SIZE));
  const renderAdminObjectLabel = (object: GameObject | null | undefined) =>
    object ? `${object.emoji} ${object.name}${object.is_banned ? "（已封禁）" : ""}` : "未设置";
  const objectSourceLabel = (object: GameObject) => objectSourceLabels[object.source ?? "llm"];
  const renderAdminObjectAction = (object: GameObject | null | undefined) =>
    object ? (
      <button
        className={object.is_banned ? "text-button compact-action" : "danger-button subtle"}
        onClick={() => void setObjectBan(object, !object.is_banned)}
        disabled={!!objectAction}
      >
        {objectAction === `ban:${object.id}` ? "处理中" : object.is_banned ? "解封" : "封禁"}
      </button>
    ) : null;
  const needsObjectBattleFields = objectEditor?.type === "equipment" || objectEditor?.type === "creature";
  const filteredCustomBattleScenes = filterAdminCustomScenes(
    customBattleScenes,
    customSceneStatusFilter,
    customSceneQuery
  );

  return (
    <section className="panel-column">
      <div className="section-heading">
        <h2>管理员后台</h2>
        {activeTab === "overview" && (
          <button className="icon-text-button" onClick={loadOverview} disabled={overviewLoading}>
            <RefreshCcw size={16} />
            {overviewLoading ? "刷新中" : "刷新概览"}
          </button>
        )}
      </div>
      <div className="admin-tab-list" role="tablist" aria-label="后台管理模块">
        {adminTabs.map(({ id, label, icon: Icon }) => (
          <button
            type="button"
            role="tab"
            id={`admin-${id}-tab`}
            aria-controls={`admin-${id}-panel`}
            aria-selected={activeTab === id}
            className={activeTab === id ? "active" : ""}
            onClick={() => setActiveTab(id)}
            key={id}
          >
            <Icon size={16} />
            <span>{label}</span>
          </button>
        ))}
      </div>

      <div
        className="admin-tab-panel admin-overview-panel"
        role="tabpanel"
        id="admin-overview-panel"
        aria-labelledby="admin-overview-tab"
        hidden={activeTab !== "overview"}
      >
        <div className="metrics-grid admin-overview-grid">
          <article className="metric-card">
            <LineChart size={18} />
            <strong>{overview?.registered_player_count ?? 0}</strong>
            <span>注册玩家</span>
          </article>
          <article className="metric-card">
            <LineChart size={18} />
            <strong>{overview?.active_player_24h_count ?? 0}</strong>
            <span>24h 活跃</span>
          </article>
          <article className="metric-card">
            <LineChart size={18} />
            <strong>{overview?.object_count ?? 0}</strong>
            <span>对象数量</span>
          </article>
          <article className="metric-card">
            <LineChart size={18} />
            <strong>{overview?.recipe_count ?? 0}</strong>
            <span>配方数量</span>
          </article>
        </div>
      </div>

      <div
        className="admin-tab-panel"
        role="tabpanel"
        id="admin-content-panel"
        aria-labelledby="admin-content-tab"
        hidden={activeTab !== "content"}
      >

      <section className="admin-subsection">
        <div className="section-heading">
          <h3>配方管理</h3>
          <div className="search-box compact">
            <Search size={17} />
            <input value={q} onChange={(event) => setQ(event.target.value)} placeholder="材料或结果" aria-label="搜索材料或结果" />
            <button className="search-clear-button" onClick={clearRecipeSearch} disabled={!q && !recipeSearched} title="清空搜索" aria-label="清空搜索">
              <Trash2 size={14} />
            </button>
            <button onClick={() => void loadRecipes(0)} disabled={recipesLoading || !q.trim()}>{recipesLoading ? "查询中" : "查询"}</button>
          </div>
        </div>
        <form className="admin-daily-form" onSubmit={createRecipe}>
          <label>
            操作
            <select value={newRecipeOperation} onChange={(event) => setNewRecipeOperation(event.target.value as "add" | "subtract")} disabled={recipeCreating}>
              <option value="add">加法</option>
              <option value="subtract">减法</option>
            </select>
          </label>
          <label>
            材料 A ID
            <input inputMode="numeric" value={newRecipeAId} onChange={(event) => setNewRecipeAId(event.target.value)} disabled={recipeCreating} required />
          </label>
          <label>
            材料 B ID
            <input inputMode="numeric" value={newRecipeBId} onChange={(event) => setNewRecipeBId(event.target.value)} disabled={recipeCreating} required />
          </label>
          <label className="admin-checkbox-row">
            <input type="checkbox" checked={newRecipeFailed} onChange={(event) => setNewRecipeFailed(event.target.checked)} disabled={recipeCreating} />
            失败配方
          </label>
          {newRecipeFailed ? (
            <label className="wide">
              失败原因
              <input value={newRecipeFailureReason} onChange={(event) => setNewRecipeFailureReason(event.target.value)} disabled={recipeCreating} maxLength={240} required />
            </label>
          ) : (
            <label>
              产物对象 ID
              <input inputMode="numeric" value={newRecipeResultId} onChange={(event) => setNewRecipeResultId(event.target.value)} disabled={recipeCreating} required />
            </label>
          )}
          <button className="primary-button" disabled={recipeCreating || !newRecipeAId.trim() || !newRecipeBId.trim() || (!newRecipeFailed && !newRecipeResultId.trim())}>
            <Save size={18} />
            {recipeCreating ? "新增中" : "新增配方"}
          </button>
        </form>
        <div className="admin-filter-row">
          <select value={status} onChange={(event) => setStatus(event.target.value)} aria-label="配方状态">
            <option value="all">全部配方</option>
            <option value="success">成功</option>
            <option value="failed">失败</option>
          </select>
          <span className="muted">{recipeSearched ? `共 ${recipeTotal} 条` : "搜索后展示配方"}</span>
          <div className="pager">
            <button onClick={() => void loadRecipes(recipePage - 1)} disabled={recipesLoading || !recipeSearched || recipePage <= 0}>上一页</button>
            <span>{recipePage + 1}/{recipePageCount}</span>
            <button onClick={() => void loadRecipes(recipePage + 1)} disabled={recipesLoading || !recipeSearched || recipePage + 1 >= recipePageCount}>下一页</button>
          </div>
        </div>
        <div className="recipe-admin-list">
          {recipesLoading && <LoadingState label="读取配方" />}
          {!recipesLoading && !recipeSearched && <EmptyState text="输入关键词搜索配方" />}
          {!recipesLoading && recipeSearched && !recipes.length && <EmptyState text="没有匹配配方" />}
          {recipes.map((recipe) => (
            <article className="recipe-admin-row" key={recipe.id}>
              <div>
                <strong>
                  {renderAdminObjectLabel(recipe.ingredient_a)} {craftOperationSymbol(recipe.operation)} {renderAdminObjectLabel(recipe.ingredient_b)}
                </strong>
                <p>
                  {recipe.failed
                    ? `失败：${recipe.failure_reason ?? "无原因"}`
                    : `产物：${renderAdminObjectLabel(recipe.result)}`}
                </p>
                {[recipe.ingredient_a, recipe.ingredient_b, recipe.result].some((object) => object?.is_banned) && (
                  <p className="form-error">
                    {[recipe.ingredient_a, recipe.ingredient_b, recipe.result].filter((object): object is GameObject => Boolean(object?.is_banned)).map(objectBanLabel).join("；")}
                  </p>
                )}
                <small>耗时 {recipe.llm_latency_ms ?? 0}ms · #{recipe.id}</small>
                <div className="admin-object-actions">
                  {renderAdminObjectAction(recipe.ingredient_a)}
                  {renderAdminObjectAction(recipe.ingredient_b)}
                  {renderAdminObjectAction(recipe.result)}
                </div>
                <div className="admin-player-actions">
                  <label>
                    产物 ID
                    <input
                      inputMode="numeric"
                      value={recipeResultInputs[recipe.id] ?? recipe.result?.id ?? ""}
                      onChange={(event) => setRecipeResultInputs((items) => ({ ...items, [recipe.id]: event.target.value }))}
                      placeholder="对象 ID"
                    />
                  </label>
                  <button onClick={() => void setRecipeResult(recipe)} disabled={!!recipeAction || !(recipeResultInputs[recipe.id] ?? recipe.result?.id ?? "").toString().trim()}>
                    {recipeAction === `result:${recipe.id}` ? "处理中" : "设为产物"}
                  </button>
                  <label>
                    失败原因
                    <input
                      value={recipeFailureInputs[recipe.id] ?? recipe.failure_reason ?? "管理员手动标记失败"}
                      onChange={(event) => setRecipeFailureInputs((items) => ({ ...items, [recipe.id]: event.target.value }))}
                      maxLength={240}
                    />
                  </label>
                  <button onClick={() => void setRecipeFailure(recipe)} disabled={!!recipeAction}>
                    {recipeAction === `fail:${recipe.id}` ? "处理中" : "标记失败"}
                  </button>
                  <button onClick={() => void regenerateRecipe(recipe)} disabled={!!recipeAction}>
                    {recipeAction === `regenerate:${recipe.id}` ? "处理中" : "重新生成"}
                  </button>
                </div>
              </div>
            </article>
          ))}
        </div>
      </section>

      <section className="admin-subsection">
        <div className="section-heading">
          <h3>合成路径分析</h3>
          <form className="search-box compact" onSubmit={loadCraftPath}>
            <Search size={17} />
            <input
              inputMode="numeric"
              value={craftPathObjectId}
              onChange={(event) => setCraftPathObjectId(event.target.value)}
              placeholder="对象 ID"
              aria-label="合成路径对象 ID"
            />
            <button disabled={craftPathLoading || !craftPathObjectId.trim()}>
              {craftPathLoading ? "分析中" : "分析"}
            </button>
          </form>
        </div>
        {craftPathLoading && <LoadingState label="分析路径" />}
        {!craftPathLoading && !craftPathResult && <EmptyState text="输入对象 ID 分析最短路径" />}
        {!craftPathLoading && craftPathResult && (
          <article className="recipe-admin-row craft-path-result">
            <div>
              <strong>{renderAdminObjectLabel(craftPathResult.target)}</strong>
              <div className="admin-object-actions">
                <span className={craftPathResult.reachable ? "status-pill" : "status-pill danger"}>
                  {craftPathResult.reachable ? "可合成" : "不可达"}
                </span>
                <span className="muted">耗时 {craftPathResult.elapsed_ms.toFixed(3)}ms</span>
                <span className="muted">依赖步骤 {craftPathResult.tree_step_count}</span>
                <span className="muted">去重步骤 {craftPathResult.unique_step_count}</span>
                <span className="muted">扫描配方 {craftPathResult.scanned_recipe_count}</span>
              </div>
              <p>
                基础元素{" "}
                {craftPathResult.base_object_ids.map((id) => `#${id}`).join(" / ") || "未定位"}
              </p>
              {craftPathResult.reachable ? (
                craftPathResult.steps.length ? (
                  <ol className="craft-path-step-list">
                    {craftPathResult.steps.map((step) => (
                      <li key={`${step.recipe_id}:${step.step}`}>
                        <strong>#{step.step}</strong>
                        <span>
                          {renderAdminObjectLabel(step.ingredient_a)} {craftOperationSymbol(step.operation)} {renderAdminObjectLabel(step.ingredient_b)}
                          {" -> "}
                          {renderAdminObjectLabel(step.result)}
                        </span>
                        <small>配方 #{step.recipe_id}</small>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <p>基础元素无需合成</p>
                )
              ) : (
                <p className="muted">没有找到从基础元素出发的成功配方路径</p>
              )}
            </div>
          </article>
        )}
      </section>

      <section className="admin-subsection">
        <div className="section-heading">
          <h3>对象管理</h3>
          <div className="search-box compact">
            <Search size={17} />
            <input value={objectQuery} onChange={(event) => setObjectQuery(event.target.value)} placeholder="对象名或 ID" aria-label="搜索对象" />
            <button className="search-clear-button" onClick={clearObjectSearch} disabled={!objectQuery && !objectsSearched} title="清空搜索" aria-label="清空搜索">
              <Trash2 size={14} />
            </button>
            <button onClick={() => void loadObjects(0)} disabled={objectsLoading || !objectQuery.trim()}>{objectsLoading ? "查询中" : "查询"}</button>
          </div>
        </div>
        <div className="admin-filter-row">
          <select value={objectType} onChange={(event) => setObjectType(event.target.value as ObjectType | "all")} aria-label="对象类型">
            <option value="all">全部对象</option>
            {objectTypes.map((type) => (
              <option value={type} key={type}>{typeLabels[type]}</option>
            ))}
          </select>
          <span className="muted">{objectsSearched ? `共 ${objectTotal} 个` : "搜索后展示对象"}</span>
          <div className="pager">
            <button onClick={() => void loadObjects(objectPage - 1)} disabled={objectsLoading || !objectsSearched || objectPage <= 0}>上一页</button>
            <span>{objectPage + 1}/{objectPageCount}</span>
            <button onClick={() => void loadObjects(objectPage + 1)} disabled={objectsLoading || !objectsSearched || objectPage + 1 >= objectPageCount}>下一页</button>
          </div>
        </div>
        <div className="admin-object-manager">
          <div className="admin-object-search-results">
            {objectsLoading && <LoadingState label="读取对象" />}
            {!objectsLoading && !objectsSearched && <EmptyState text="输入对象名或 ID 搜索" />}
            {!objectsLoading && objectsSearched && !objects.length && <EmptyState text="没有匹配对象" />}
            {objects.map((object) => (
              <button
                className={["admin-object-result", objectEditor?.id === object.id ? "active" : "", object.is_banned ? "banned" : ""].filter(Boolean).join(" ")}
                key={object.id}
                onClick={() => setObjectEditor(objectEditorFromObject(object))}
                type="button"
              >
                <span>{object.emoji}</span>
                <strong>{object.name}</strong>
                <small>#{object.id} · {typeLabels[object.type]} · {objectSourceLabel(object)}{object.background ? ` · ${object.background}` : ""}</small>
              </button>
            ))}
          </div>
          {objectEditor ? (
            <form className="admin-object-editor" onSubmit={saveObject}>
              <label>
                名称
                <input value={objectEditor.name} onChange={(event) => setObjectEditor({ ...objectEditor, name: event.target.value })} minLength={1} maxLength={120} required />
              </label>
              <label>
                Emoji
                <input value={objectEditor.emoji} onChange={(event) => setObjectEditor({ ...objectEditor, emoji: event.target.value })} minLength={1} maxLength={16} required />
              </label>
              <label>
                类型
                <select value={objectEditor.type} onChange={(event) => setObjectEditor({ ...objectEditor, type: event.target.value as ObjectType })}>
                  {objectTypes.map((type) => (
                    <option value={type} key={type}>{typeLabels[type]}</option>
                  ))}
                </select>
              </label>
              <label className="wide">
                描述
                <textarea value={objectEditor.description} onChange={(event) => setObjectEditor({ ...objectEditor, description: event.target.value })} required={needsObjectBattleFields} />
              </label>
              {objectEditor.type === "creature" && (
                <label>
                  角色简介
                  <input value={objectEditor.character_summary} onChange={(event) => setObjectEditor({ ...objectEditor, character_summary: event.target.value })} maxLength={50} required />
                </label>
              )}
              {needsObjectBattleFields && (
                <>
                  <label>
                    背景
                    <select value={objectEditor.background} onChange={(event) => setObjectEditor({ ...objectEditor, background: event.target.value })} required>
                      <option value="">选择背景</option>
                      {objectBackgrounds.map((background) => (
                        <option value={background} key={background}>{background}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    特长
                    <input value={objectEditor.specialty} onChange={(event) => setObjectEditor({ ...objectEditor, specialty: event.target.value })} maxLength={120} required />
                  </label>
                  <label>
                    弱点
                    <input value={objectEditor.weakness} onChange={(event) => setObjectEditor({ ...objectEditor, weakness: event.target.value })} maxLength={120} required />
                  </label>
                </>
              )}
              <label className="admin-checkbox-row">
                <input type="checkbox" checked={objectEditor.is_banned} onChange={(event) => setObjectEditor({ ...objectEditor, is_banned: event.target.checked })} />
                封禁对象
              </label>
              {objectEditor.is_banned && (
                <label className="wide">
                  封禁原因
                  <textarea value={objectEditor.ban_reason} onChange={(event) => setObjectEditor({ ...objectEditor, ban_reason: event.target.value })} maxLength={500} />
                </label>
              )}
              <button className="primary-button" disabled={objectSaving || !objectEditor.name.trim() || !objectEditor.emoji.trim()}>
                <Save size={18} />
                {objectSaving ? "保存中" : "保存对象"}
              </button>
            </form>
          ) : (
            <EmptyState text="选择对象后编辑信息" />
          )}
        </div>
      </section>
      </div>

      <div
        className="admin-tab-panel"
        role="tabpanel"
        id="admin-operations-panel"
        aria-labelledby="admin-operations-tab"
        hidden={activeTab !== "operations"}
      >
      <section className="admin-subsection">
        <div className="section-heading">
          <h3>AI 服务</h3>
          <button className="icon-text-button" onClick={loadLlmProvider} disabled={llmProviderLoading || llmProviderSaving}>
            <RefreshCcw size={16} />
            {llmProviderLoading ? "读取中" : "刷新"}
          </button>
        </div>
        {llmProviderLoading && !llmProviderSettings ? (
          <LoadingState label="读取 AI 服务" />
        ) : llmProviderSettings ? (
          <div className="admin-llm-provider-control">
            <div className="segmented" role="group" aria-label="AI 服务供应商">
              {llmProviderSettings.options.map((option) => (
                <button
                  type="button"
                  className={llmProviderSettings.active_provider === option.name ? "active" : ""}
                  disabled={!option.available || llmProviderSaving}
                  onClick={() => void switchLlmProvider(option.name)}
                  title={option.available ? `切换到 ${option.label}` : `${option.label} 尚未配置`}
                  key={option.name}
                >
                  {option.label}
                </button>
              ))}
            </div>
            <div className="admin-llm-provider-options">
              {llmProviderSettings.options.map((option) => (
                <div className="admin-llm-provider-option" key={option.name}>
                  <strong>{option.label}</strong>
                  <span>{option.model}</span>
                  <span>{option.diamonds_per_million_tokens.toLocaleString()} 钻石 / 百万 token</span>
                  <span className={`status-pill ${option.configured ? "" : "danger"}`}>
                    {option.configured ? "已配置" : "未配置"}
                  </span>
                  <button
                    className="icon-button"
                    type="button"
                    disabled={llmProviderSaving}
                    onClick={() => setLlmProviderEditor(llmProviderEditorFromOption(option))}
                    title={`配置 ${option.label}`}
                    aria-label={`配置 ${option.label}`}
                  >
                    <Settings2 size={17} />
                  </button>
                </div>
              ))}
            </div>
            {llmProviderEditor && (
              <form className="admin-llm-provider-form" onSubmit={saveLlmProviderProfile}>
                <div className="section-heading">
                  <h4>{llmProviderEditor.label}</h4>
                </div>
                <label>
                  模型
                  <input
                    value={llmProviderEditor.model}
                    onChange={(event) => setLlmProviderEditor({ ...llmProviderEditor, model: event.target.value })}
                    minLength={1}
                    maxLength={120}
                    required
                    disabled={llmProviderSaving}
                  />
                </label>
                <label>
                  每百万 token 折合钻石
                  <input
                    type="number"
                    value={llmProviderEditor.diamondsPerMillionTokens}
                    onChange={(event) => setLlmProviderEditor({ ...llmProviderEditor, diamondsPerMillionTokens: event.target.value })}
                    min={0}
                    max={1_000_000}
                    step={1}
                    required
                    disabled={llmProviderSaving}
                  />
                </label>
                <label>
                  调用参数（JSON）
                  <textarea
                    value={llmProviderEditor.requestParametersText}
                    onChange={(event) => setLlmProviderEditor({ ...llmProviderEditor, requestParametersText: event.target.value })}
                    maxLength={8_000}
                    spellCheck={false}
                    disabled={llmProviderSaving}
                  />
                </label>
                <div className="action-row">
                  <button className="text-button" type="button" onClick={() => setLlmProviderEditor(null)} disabled={llmProviderSaving}>
                    取消
                  </button>
                  <button className="primary-button" disabled={llmProviderSaving || !llmProviderEditor.model.trim()}>
                    <Save size={17} />
                    {llmProviderSaving ? "保存中" : "保存配置"}
                  </button>
                </div>
              </form>
            )}
          </div>
        ) : (
          <EmptyState text="暂无 AI 服务配置" />
        )}
      </section>

      <section className="admin-subsection">
        <div className="section-heading">
          <h3>日赛主题</h3>
          <button className="icon-text-button" onClick={loadDailyContest} disabled={dailyLoading || dailySaving}>
            <RefreshCcw size={16} />
            {dailyLoading ? "读取中" : "读取今日"}
          </button>
        </div>
        <form className="admin-daily-form" onSubmit={saveDailyContest}>
          <label>
            主题标题
            <input value={dailyTitle} onChange={(event) => setDailyTitle(event.target.value)} minLength={1} maxLength={80} required disabled={dailyLoading || dailySaving} />
          </label>
          <label>
            主题描述
            <textarea value={dailyDescription} onChange={(event) => setDailyDescription(event.target.value)} minLength={1} maxLength={240} required disabled={dailyLoading || dailySaving} />
          </label>
          <label>
            评判目标
            <input value={dailyGoal} onChange={(event) => setDailyGoal(event.target.value)} minLength={1} maxLength={160} required disabled={dailyLoading || dailySaving} />
          </label>
          <label>
            限制条件，每行一条，2 到 4 条
            <textarea value={dailyConstraints} onChange={(event) => setDailyConstraints(event.target.value)} required disabled={dailyLoading || dailySaving} />
          </label>
          <p className="muted">保存后会清空今日前五榜单和所有玩家今日提交记录，所有玩家恢复 3 次日赛提交机会。</p>
          <button className="primary-button" disabled={dailyLoading || dailySaving || !dailyTitle.trim() || !dailyDescription.trim() || !dailyGoal.trim()}>
            <Save size={18} />
            {dailySaving ? "保存中" : "保存并重置日赛"}
          </button>
        </form>
      </section>
      <section className="admin-subsection">
        <div className="section-heading">
          <h3>竞速主挑战</h3>
          <button className="icon-text-button" onClick={loadSpeedrunMainChallenge} disabled={speedrunChallengeLoading || speedrunChallengeSaving}>
            <RefreshCcw size={16} />
            {speedrunChallengeLoading ? "读取中" : "刷新"}
          </button>
        </div>
        <article className="admin-speedrun-challenge-card">
          <strong>
            {speedrunMainChallenge?.object
              ? `${speedrunMainChallenge.object.emoji} ${speedrunMainChallenge.object.name}`
              : speedrunMainChallenge?.detail ?? "尚未读取"}
          </strong>
          <span>当前 ID：{speedrunMainChallenge?.object_id ?? "未设置"}</span>
        </article>
        <form className="admin-daily-form" onSubmit={saveSpeedrunMainChallenge}>
          <label>
            主挑战对象 ID
            <input
              inputMode="numeric"
              value={speedrunMainChallengeInput}
              onChange={(event) => setSpeedrunMainChallengeInput(event.target.value)}
              disabled={speedrunChallengeLoading || speedrunChallengeSaving}
              required
            />
          </label>
          <button className="primary-button" disabled={speedrunChallengeLoading || speedrunChallengeSaving || !speedrunMainChallengeInput.trim()}>
            <Save size={18} />
            {speedrunChallengeSaving ? "保存中" : "保存主挑战"}
          </button>
        </form>
      </section>
      </div>

      <div
        className="admin-tab-panel"
        role="tabpanel"
        id="admin-scenes-panel"
        aria-labelledby="admin-scenes-tab"
        hidden={activeTab !== "scenes"}
      >

      <section className="admin-subsection">
        <div className="section-heading">
          <div>
            <h3>自定义战斗场景</h3>
            <p className="muted admin-section-summary">共 {customBattleScenes.length} 个，当前展示 {filteredCustomBattleScenes.length} 个</p>
          </div>
          <button className="icon-text-button" onClick={loadCustomBattleScenes} disabled={customScenesLoading || !!customSceneAction}>
            <RefreshCcw size={16} />
            {customScenesLoading ? "读取中" : "刷新"}
          </button>
        </div>
        <div className="admin-scene-toolbar">
          <div className="search-box compact">
            <Search size={17} />
            <input
              value={customSceneQuery}
              onChange={(event) => setCustomSceneQuery(event.target.value)}
              placeholder="场景、创建者或 ID"
              aria-label="搜索自定义场景"
            />
            <button
              className="search-clear-button"
              onClick={() => setCustomSceneQuery("")}
              disabled={!customSceneQuery}
              title="清空搜索"
              aria-label="清空场景搜索"
            >
              <Trash2 size={14} />
            </button>
          </div>
          <select
            value={customSceneStatusFilter}
            onChange={(event) => setCustomSceneStatusFilter(event.target.value as CustomSceneStatusFilter)}
            aria-label="筛选场景状态"
          >
            <option value="all">全部状态</option>
            <option value="active">公开中</option>
            <option value="archived">已归档</option>
            <option value="admin_disabled">管理员下架</option>
          </select>
        </div>
        <div className="admin-custom-scene-list">
          {customScenesLoading && <LoadingState label="读取自定义场景" />}
          {!customScenesLoading && !customBattleScenes.length && <EmptyState text="暂无玩家自定义场景" />}
          {!customScenesLoading && !!customBattleScenes.length && !filteredCustomBattleScenes.length && (
            <EmptyState text="没有匹配的自定义场景" />
          )}
          {filteredCustomBattleScenes.map((scene) => (
            <article className="admin-custom-scene-row" key={scene.id}>
              <div className="admin-custom-scene-title">
                <div className="admin-custom-scene-identity">
                  <span>{scene.icon}</span>
                  <div>
                    <strong>{scene.title}</strong>
                    <small>{scene.creator_nickname || "未知玩家"} · {scene.id} · 版本 {scene.revision} · 热度 {scene.heat}人</small>
                  </div>
                </div>
                <span className={`status-pill ${scene.status === "admin_disabled" ? "danger" : ""}`}>{customSceneStatusLabel(scene.status)}</span>
              </div>
              <details className="admin-custom-scene-details">
                <summary>查看场景说明与审核详情</summary>
                <div>
                  <p>{scene.description}</p>
                  {scene.review_reason && <small><strong>审核结论：</strong>{scene.review_reason}</small>}
                  {scene.admin_disabled_reason && <p className="form-error"><strong>下架原因：</strong>{scene.admin_disabled_reason}</p>}
                  <small>创建 {new Date(scene.created_at).toLocaleString()} · 更新 {new Date(scene.updated_at).toLocaleString()}</small>
                </div>
              </details>
              <div className="action-row admin-custom-scene-actions">
                {scene.status === "admin_disabled" ? (
                  <button onClick={() => void setCustomBattleSceneStatus(scene, "active")} disabled={!!customSceneAction}><RotateCcw size={15} />恢复</button>
                ) : (
                  <button className="danger-button subtle" onClick={() => void setCustomBattleSceneStatus(scene, "admin_disabled")} disabled={!!customSceneAction}><Ban size={15} />强制下架</button>
                )}
              </div>
            </article>
          ))}
        </div>
      </section>
      </div>

      <div
        className="admin-tab-panel"
        role="tabpanel"
        id="admin-players-panel"
        aria-labelledby="admin-players-tab"
        hidden={activeTab !== "players"}
      >
      <section className="admin-subsection">
        <div className="section-heading">
          <h3>玩家管理</h3>
          <div className="search-box compact">
            <Search size={17} />
            <input value={playerQuery} onChange={(event) => setPlayerQuery(event.target.value)} placeholder="登录名/username、昵称、IP 或 ID" aria-label="搜索玩家" />
            <button className="search-clear-button" onClick={clearPlayerSearch} disabled={!playerQuery && !playersSearched} title="清空搜索" aria-label="清空搜索">
              <Trash2 size={14} />
            </button>
            <button onClick={() => void loadPlayers(0)} disabled={playersLoading || !playerQuery.trim()}>{playersLoading ? "查询中" : "查询"}</button>
          </div>
        </div>
        <div className="admin-filter-row">
          <span className="muted">{playersSearched ? `共 ${playerTotal} 人` : "搜索后展示玩家"}</span>
          <span className="muted">每页 {ADMIN_PAGE_SIZE}</span>
          <div className="pager">
            <button onClick={() => void loadPlayers(playerPage - 1)} disabled={playersLoading || !playersSearched || playerPage <= 0}>上一页</button>
            <span>{playerPage + 1}/{playerPageCount}</span>
            <button onClick={() => void loadPlayers(playerPage + 1)} disabled={playersLoading || !playersSearched || playerPage + 1 >= playerPageCount}>下一页</button>
          </div>
        </div>
        <div className="admin-player-list">
          {playersLoading && <LoadingState label="读取玩家" />}
          {!playersLoading && !playersSearched && <EmptyState text="输入关键词搜索玩家" />}
          {!playersLoading && playersSearched && !players.length && <EmptyState text="没有匹配玩家" />}
          {players.map((player) => (
            <article className="admin-player-row" key={player.id}>
              <div className="admin-player-summary">
                <strong>{player.nickname}</strong>
                <span>{player.login}</span>
                <em>{player.is_admin ? "管理员" : player.is_banned ? "已封禁" : "玩家"}</em>
              </div>
              <small>钻石 {player.diamonds} · 许愿值 {player.wish_points} · 免费体力 {player.stamina}/{player.stamina_max} · 永久体力 {player.permanent_stamina} · 挑战 {player.battle_chances}</small>
              <small>{player.discovered_count} 发现 · {player.battle_count} 战斗</small>
              <small>
                最后登录 {player.last_login_at ? new Date(player.last_login_at).toLocaleString() : "未记录"} · IP {player.last_login_ip || "未记录"}
              </small>
              <div className="admin-player-actions">
                <label>
                  昵称
                  <input
                    value={nicknameInputs[player.id] ?? player.nickname}
                    onChange={(event) => setNicknameInputs((items) => ({ ...items, [player.id]: event.target.value }))}
                    maxLength={40}
                    placeholder="新昵称"
                  />
                </label>
                <button
                  onClick={() => void updatePlayerNickname(player)}
                  disabled={!!playerAction || (nicknameInputs[player.id] ?? player.nickname).trim() === player.nickname}
                >
                  {playerAction === `nickname:${player.id}` ? "处理中" : "改昵称"}
                </button>
                <label>
                  加钻石
                  <input
                    inputMode="numeric"
                    min={1}
                    type="number"
                    value={diamondInputs[player.id] ?? ""}
                    onChange={(event) => setDiamondInputs((items) => ({ ...items, [player.id]: event.target.value }))}
                    placeholder="数量"
                  />
                </label>
                <button onClick={() => void addPlayerDiamonds(player)} disabled={!!playerAction || !diamondInputs[player.id]}>
                  {playerAction === `diamonds:${player.id}` ? "处理中" : "增加"}
                </button>
                <label>
                  加许愿值
                  <input
                    inputMode="numeric"
                    min={1}
                    type="number"
                    value={wishPointInputs[player.id] ?? ""}
                    onChange={(event) => setWishPointInputs((items) => ({ ...items, [player.id]: event.target.value }))}
                    placeholder="数量"
                  />
                </label>
                <button onClick={() => void addPlayerWishPoints(player)} disabled={!!playerAction || !wishPointInputs[player.id]}>
                  {playerAction === `wish-points:${player.id}` ? "处理中" : "增加"}
                </button>
                <label>
                  发放对象
                  <input
                    inputMode="numeric"
                    min={1}
                    type="number"
                    value={grantObjectInputs[player.id] ?? ""}
                    onChange={(event) => setGrantObjectInputs((items) => ({ ...items, [player.id]: event.target.value }))}
                    placeholder="对象 ID"
                  />
                </label>
                <label>
                  发放备注
                  <input
                    value={grantObjectNotes[player.id] ?? ""}
                    onChange={(event) => setGrantObjectNotes((items) => ({ ...items, [player.id]: event.target.value }))}
                    maxLength={240}
                    placeholder="可选"
                  />
                </label>
                <button onClick={() => void grantPlayerObject(player)} disabled={!!playerAction || !grantObjectInputs[player.id]}>
                  {playerAction === `object:${player.id}` ? "处理中" : "发放"}
                </button>
                <label>
                  新密码
                  <input
                    type="password"
                    value={passwordInputs[player.id] ?? ""}
                    onChange={(event) => setPasswordInputs((items) => ({ ...items, [player.id]: event.target.value }))}
                    placeholder="至少8位"
                  />
                </label>
                <button onClick={() => void resetPlayerPassword(player)} disabled={!!playerAction || (passwordInputs[player.id] ?? "").length < 8}>
                  {playerAction === `password:${player.id}` ? "处理中" : "重置密码"}
                </button>
                <button
                  className={player.is_banned ? "text-button compact-action" : "danger-button subtle"}
                  onClick={() => void setPlayerBan(player, !player.is_banned)}
                  disabled={!!playerAction || player.is_admin}
                >
                  {playerAction === `ban:${player.id}` ? "处理中" : player.is_banned ? "解封" : "封禁"}
                </button>
              </div>
            </article>
          ))}
        </div>
      </section>
      </div>

      <div className="admin-tab-panel admin-overview-secondary" hidden={activeTab !== "overview"}>
      <section className="admin-subsection">
        <div className="section-heading">
          <h3>运行指标</h3>
          <button className="icon-text-button" onClick={loadMetrics} disabled={metricsLoading}>
            <RefreshCcw size={16} />
            {metricsLoading ? "刷新中" : "刷新"}
          </button>
        </div>
        {metricsLoading ? (
          <LoadingState label="读取指标" />
        ) : metrics ? (
          <div className="metrics-grid">
            <article className="metric-card">
              <LineChart size={18} />
              <strong>{formatDuration(metrics.uptime_seconds)}</strong>
              <span>启动 {new Date(metrics.started_at).toLocaleString()}</span>
            </article>
            {Object.entries(metrics.counters).map(([name, value]) => (
              <article className="metric-card" key={name}>
                <LineChart size={18} />
                <strong>{value}</strong>
                <span>{name}</span>
              </article>
            ))}
            {Object.entries(metrics.timers).map(([name, value]) => (
              <article className="metric-card" key={name}>
                <LineChart size={18} />
                <strong>{formatMs(value.avg_ms)}</strong>
                <span>
                  {name} · {value.count} 次 · 峰值 {formatMs(value.max_ms)}
                </span>
              </article>
            ))}
          </div>
        ) : (
          <EmptyState text="暂无指标" />
        )}
      </section>

      <section className="admin-subsection">
        <div className="section-heading">
          <h3>审计日志</h3>
          <button className="icon-text-button" onClick={loadAudits} disabled={auditsLoading}>
            <RefreshCcw size={16} />
            {auditsLoading ? "刷新中" : "刷新"}
          </button>
        </div>
        <div className="audit-list">
          {auditsLoading && <LoadingState label="读取审计" />}
          {!auditsLoading && !audits.length && <EmptyState text="暂无审计日志" />}
          {audits.map((audit) => (
            <article className="audit-row" key={audit.id}>
              <strong>{audit.action}</strong>
              <span>{audit.target}</span>
              <small>{audit.admin_nickname ?? (audit.admin_user_id ? `#${audit.admin_user_id}` : "系统")} · {new Date(audit.created_at).toLocaleString()}</small>
              <details>
                <summary>详情</summary>
                <pre>{audit.detail_json}</pre>
              </details>
            </article>
          ))}
        </div>
      </section>
      </div>
    </section>
  );
}
