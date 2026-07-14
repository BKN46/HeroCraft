import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api, type ApiRequestOptions, isAbortError, setRecoverableErrorHandler, setUnauthorizedHandler } from "./api";
import { cacheObjects, listCachedObjects, replaceCachedObjects } from "./db";
import { normalizeGameObject, sortObjectsByEmoji } from "./gameRules";
import type { GameObject, Loadout, ObjectCategory, ObjectListResponse, User } from "./types";

type GameNotification = {
  id: number;
  message: string;
};

type GameStore = {
  user: User | null;
  authLoading: boolean;
  objects: GameObject[];
  objectCategories: ObjectCategory[];
  loadouts: Loadout[];
  loadoutsLoading: boolean;
  notification: GameNotification | null;
  completeAuth: (user: User) => Promise<void>;
  logout: () => Promise<void>;
  refreshUser: (options?: ApiRequestOptions) => Promise<void>;
  setCurrentUser: (user: User) => void;
  patchCurrentUser: (patch: Partial<User>) => void;
  loadObjects: (options?: ApiRequestOptions) => Promise<void>;
  loadObjectCategories: (options?: ApiRequestOptions) => Promise<void>;
  setObjectCategories: (categories: ObjectCategory[]) => void;
  replaceObjects: (objects: GameObject[]) => Promise<void>;
  upsertObject: (object: GameObject) => Promise<void>;
  loadLoadouts: (options?: ApiRequestOptions) => Promise<void>;
  upsertLoadout: (loadout: Loadout) => void;
  notify: (message: string) => void;
  clearNotification: () => void;
};

const GameStoreContext = createContext<GameStore | null>(null);
const OBJECT_PAGE_SIZE = 500;
export const TOAST_AUTO_DISMISS_MS = 5000;

export function shouldDismissNotification(current: GameNotification | null, timeoutNotificationId: number): boolean {
  return current?.id === timeoutNotificationId;
}

export async function fetchAllObjects(
  fetchPage: (params: string, options?: ApiRequestOptions) => Promise<ObjectListResponse>,
  options: ApiRequestOptions = {}
): Promise<GameObject[]> {
  let offset = 0;
  let total = Number.POSITIVE_INFINITY;
  const all: GameObject[] = [];
  while (all.length < total) {
    const response = await fetchPage(`?limit=${OBJECT_PAGE_SIZE}&offset=${offset}`, options);
    if (options.signal?.aborted) return [];
    total = response.total;
    all.push(...response.items);
    if (!response.items.length) break;
    offset += response.limit;
  }
  return all;
}

export function patchUser(currentUser: User | null, patch: Partial<User>): User | null {
  return currentUser ? { ...currentUser, ...patch } : currentUser;
}

export function upsertLoadoutRow(items: Loadout[], loadout: Loadout): Loadout[] {
  return [
    ...items.filter((item) => !(item.mode === loadout.mode && item.scene_id === loadout.scene_id)),
    loadout
  ];
}

export function GameStateProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [objects, setObjects] = useState<GameObject[]>([]);
  const [objectCategories, setObjectCategoriesState] = useState<ObjectCategory[]>([]);
  const [loadouts, setLoadouts] = useState<Loadout[]>([]);
  const [loadoutsLoading, setLoadoutsLoading] = useState(false);
  const [notification, setNotification] = useState<GameNotification | null>(null);
  const notificationIdRef = useRef(0);

  const notify = useCallback((message: string) => {
    notificationIdRef.current += 1;
    setNotification({ id: notificationIdRef.current, message });
  }, []);

  const clearNotification = useCallback(() => {
    setNotification(null);
  }, []);

  useEffect(() => {
    if (!notification) return;
    const timeout = window.setTimeout(() => {
      setNotification((current) => (shouldDismissNotification(current, notification.id) ? null : current));
    }, TOAST_AUTO_DISMISS_MS);
    return () => window.clearTimeout(timeout);
  }, [notification]);

  const clearSession = useCallback(() => {
    setUser(null);
    setObjects([]);
    setObjectCategoriesState([]);
    setLoadouts([]);
  }, []);

  const replaceObjects = useCallback(async (nextObjects: GameObject[]) => {
    const sorted = sortObjectsByEmoji(nextObjects.map(normalizeGameObject));
    setObjects(sorted);
    await replaceCachedObjects(sorted);
  }, []);

  const upsertObject = useCallback(async (object: GameObject) => {
    const normalized = normalizeGameObject(object);
    setObjects((current) => sortObjectsByEmoji([...current.filter((item) => item.id !== normalized.id), normalized]));
    await cacheObjects([normalized]);
  }, []);

  const loadObjects = useCallback(async (options: ApiRequestOptions = {}) => {
    let cached: GameObject[] = [];
    try {
      cached = await listCachedObjects();
    } catch {
      // Local cache failure must not prevent the server-backed object library from loading.
    }
    if (cached.length && !options.signal?.aborted) setObjects(cached);
    const allObjects = await fetchAllObjects(api.objects, options);
    if (options.signal?.aborted) return;
    await replaceObjects(allObjects);
  }, [replaceObjects]);

  const loadObjectCategories = useCallback(async (options: ApiRequestOptions = {}) => {
    const rows = await api.objectCategories(options);
    if (!options.signal?.aborted) setObjectCategoriesState(rows);
  }, []);

  const loadLoadouts = useCallback(async (options: ApiRequestOptions = {}) => {
    setLoadoutsLoading(true);
    try {
      const rows = await api.loadouts(options);
      if (!options.signal?.aborted) setLoadouts(rows);
    } finally {
      if (!options.signal?.aborted) setLoadoutsLoading(false);
    }
  }, []);

  const refreshUser = useCallback(async (options: ApiRequestOptions = {}) => {
    const response = await api.me(options);
    if (!options.signal?.aborted) setUser(response.user);
  }, []);

  const completeAuth = useCallback(async (nextUser: User) => {
    setUser(nextUser);
    await Promise.allSettled([loadObjects(), loadObjectCategories(), loadLoadouts()]);
  }, [loadLoadouts, loadObjectCategories, loadObjects]);

  const logout = useCallback(async () => {
    await api.logout({ suppressRecoverableError: true });
    clearSession();
  }, [clearSession]);

  const setCurrentUser = useCallback((nextUser: User) => {
    setUser(nextUser);
  }, []);

  const patchCurrentUser = useCallback((patch: Partial<User>) => {
    setUser((currentUser) => patchUser(currentUser, patch));
  }, []);

  const upsertLoadout = useCallback((loadout: Loadout) => {
    setLoadouts((items) => upsertLoadoutRow(items, loadout));
  }, []);

  const setObjectCategories = useCallback((categories: ObjectCategory[]) => {
    setObjectCategoriesState(categories);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      clearSession();
      notify("登录状态已失效");
    });
    setRecoverableErrorHandler((message) => {
      notify(message);
    });

    const controller = new AbortController();
    async function boot() {
      try {
        const response = await api.me({ signal: controller.signal, suppressRecoverableError: true, timeoutMs: 15_000 });
        if (controller.signal.aborted) return;
        setUser(response.user);
      } catch (error) {
        if (!isAbortError(error)) clearSession();
        return;
      } finally {
        if (!controller.signal.aborted) setAuthLoading(false);
      }

      const results = await Promise.allSettled([
        loadObjects({ signal: controller.signal, suppressRecoverableError: true, timeoutMs: 30_000 }),
        loadObjectCategories({ signal: controller.signal, suppressRecoverableError: true, timeoutMs: 30_000 }),
        loadLoadouts({ signal: controller.signal, suppressRecoverableError: true, timeoutMs: 30_000 })
      ]);
      if (!controller.signal.aborted && results.some((result) => result.status === "rejected")) {
        notify("部分游戏数据加载失败，请稍后刷新");
      }
    }

    void boot();
    return () => {
      controller.abort();
      setUnauthorizedHandler(null);
      setRecoverableErrorHandler(null);
    };
  }, [clearSession, loadLoadouts, loadObjectCategories, loadObjects, notify]);

  const value = useMemo<GameStore>(
    () => ({
      user,
      authLoading,
      objects,
      objectCategories,
      loadouts,
      loadoutsLoading,
      notification,
      completeAuth,
      logout,
      refreshUser,
      setCurrentUser,
      patchCurrentUser,
      loadObjects,
      loadObjectCategories,
      setObjectCategories,
      replaceObjects,
      upsertObject,
      loadLoadouts,
      upsertLoadout,
      notify,
      clearNotification
    }),
    [
      authLoading,
      clearNotification,
      completeAuth,
      loadLoadouts,
      loadObjects,
      loadObjectCategories,
      loadouts,
      loadoutsLoading,
      logout,
      notification,
      notify,
      objects,
      objectCategories,
      patchCurrentUser,
      refreshUser,
      replaceObjects,
      setCurrentUser,
      setObjectCategories,
      upsertObject,
      upsertLoadout,
      user
    ]
  );

  return <GameStoreContext.Provider value={value}>{children}</GameStoreContext.Provider>;
}

export function useGameStore(): GameStore {
  const value = useContext(GameStoreContext);
  if (!value) throw new Error("useGameStore must be used inside GameStateProvider");
  return value;
}
