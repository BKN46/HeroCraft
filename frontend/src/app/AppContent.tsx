import { Boxes, FlaskConical, Gamepad2, Gift, Lamp, LogOut } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { siQq } from "simple-icons";
import { useGameStore } from "../gameStore";
import { CraftPanel } from "../features/craft/CraftPanel";
import { SpeedrunPanel } from "../features/speedrun/SpeedrunPanel";
import { PlazaPanel } from "../features/plaza/PlazaPanel";
import { BountyPanel } from "../features/bounties/BountyPanel";
import { WishingLampPanel } from "../features/lamp/WishingLampPanel";
import { LoadoutPanel } from "../features/loadouts/LoadoutPanel";
import { BattlePanel } from "../features/battle/BattlePanel";
import { DailyContestPanel } from "../features/daily/DailyContestPanel";
import { SocialPanel } from "../features/social/SocialPanel";
import { MessagesPanel } from "../features/messages/MessagesPanel";
import { RedeemPanel } from "../features/redeem/RedeemPanel";
import { AccountPanel } from "../features/account/AccountPanel";
import { AdminPanel } from "../features/admin/AdminPanel";
import { AuthScreen } from "../features/auth/AuthScreen";
import { DESKTOP_OBJECT_CARD_SCALE_STORAGE_KEY, MOBILE_OBJECT_CARD_SCALE_STORAGE_KEY, formatCompactCountdown, initialStoredScale, type CraftSlotItem, type Tab, useMediaQuery, useNow } from "../shared/common";
import { navItems } from "./tabs";
import { useHashTab } from "./useHashTab";

export function AppContent() {
  const {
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
  } = useGameStore();
  const [activeTab, setActiveTab] = useHashTab(user?.is_admin);
  const [mobileObjectCardScale, setMobileObjectCardScale] = useState(() => initialStoredScale(MOBILE_OBJECT_CARD_SCALE_STORAGE_KEY));
  const [desktopObjectCardScale, setDesktopObjectCardScale] = useState(() => initialStoredScale(DESKTOP_OBJECT_CARD_SCALE_STORAGE_KEY));
  const [pendingCraftSlot, setPendingCraftSlot] = useState<CraftSlotItem | null>(null);
  const now = useNow();
  const isNarrowViewport = useMediaQuery("(max-width: 860px)");
  const staminaRefreshAtRef = useRef<number | null>(null);
  const nextStaminaAt = user?.stamina_next_recovery_at ? new Date(user.stamina_next_recovery_at).getTime() : null;
  const nextStaminaReserveAt = user?.stamina_reserve_next_recovery_at ? new Date(user.stamina_reserve_next_recovery_at).getTime() : null;
  const nextStaminaRefreshAt =
    user && user.stamina < user.stamina_max
      ? nextStaminaAt
      : user && user.stamina_reserve < user.stamina_reserve_max
        ? nextStaminaReserveAt
        : null;

  useEffect(() => {
    if (!user) setActiveTab("craft");
  }, [user]);

  useEffect(() => {
    if (!user || !nextStaminaRefreshAt || nextStaminaRefreshAt > now) return;
    if (staminaRefreshAtRef.current === nextStaminaRefreshAt) return;
    staminaRefreshAtRef.current = nextStaminaRefreshAt;
    void refreshUser({ suppressRecoverableError: true }).finally(() => {
      window.setTimeout(() => {
        if (staminaRefreshAtRef.current === nextStaminaRefreshAt) staminaRefreshAtRef.current = null;
      }, 1000);
    });
  }, [nextStaminaRefreshAt, now, refreshUser, user]);

  async function handleLogout() {
    await logout();
  }

  if (authLoading) {
    return <div className="boot-screen">HeroCraft</div>;
  }

  if (!user) {
    return (
      <AuthScreen
        onAuthed={async (nextUser) => {
          await completeAuth(nextUser);
        }}
      />
    );
  }

  let sidePanel: ReactNode = null;
  if (activeTab === "plaza") {
    sidePanel = (
      <PlazaPanel
        objects={objects}
        user={user}
        onSetCraftSlot={(slot) => {
          setPendingCraftSlot(slot);
          setActiveTab("craft");
        }}
        onToast={notify}
      />
    );
  } else if (activeTab === "bounties") {
    sidePanel = (
      <BountyPanel
        objects={objects}
        user={user}
        onSetCraftSlot={(slot) => {
          setPendingCraftSlot(slot);
          setActiveTab("craft");
        }}
        onUserPatched={patchCurrentUser}
        onUserRefresh={async () => {
          await refreshUser({ suppressRecoverableError: true });
        }}
        onToast={notify}
      />
    );
  } else if (activeTab === "lamp") {
    sidePanel = (
      <WishingLampPanel
        currentUser={user}
        onObjectReceived={upsertObject}
        onObjectsRefresh={async () => {
          await loadObjects({ suppressRecoverableError: true });
        }}
        onUserPatched={patchCurrentUser}
        onUserRefresh={async () => {
          await refreshUser({ suppressRecoverableError: true });
        }}
        onToast={notify}
      />
    );
  } else if (activeTab === "loadouts") {
    sidePanel = (
      <LoadoutPanel
        objects={objects}
        loadouts={loadouts}
        loading={loadoutsLoading}
        onLoadoutsRefresh={loadLoadouts}
        onLoadoutSaved={upsertLoadout}
        onToast={notify}
      />
    );
  } else if (activeTab === "battle") {
    sidePanel = (
      <BattlePanel
        currentUser={user}
        onUserChanged={async () => {
          await refreshUser();
        }}
        onObjectsRefresh={async () => {
          await loadObjects({ suppressRecoverableError: true });
        }}
      />
    );
  } else if (activeTab === "daily") {
    sidePanel = <DailyContestPanel objects={objects} onToast={notify} />;
  } else if (activeTab === "social") {
    sidePanel = (
      <SocialPanel
        currentUser={user}
        onToast={notify}
        onUserChanged={async () => {
          await refreshUser();
        }}
      />
    );
  } else if (activeTab === "messages") {
    sidePanel = <MessagesPanel currentUser={user} />;
  } else if (activeTab === "redeem") {
    sidePanel = (
      <RedeemPanel
        isAdmin={user.is_admin}
        onToast={notify}
        onUserChanged={async () => {
          await refreshUser();
        }}
        onWalletChanged={(patch) => {
          patchCurrentUser(patch);
        }}
        currentUser={user}
      />
    );
  } else if (activeTab === "account") {
    sidePanel = (
      <AccountPanel
        user={user}
        mobileObjectCardScale={mobileObjectCardScale}
        desktopObjectCardScale={desktopObjectCardScale}
        onMobileObjectCardScaleChanged={setMobileObjectCardScale}
        onDesktopObjectCardScaleChanged={setDesktopObjectCardScale}
        onUserChanged={setCurrentUser}
        onObjectsReset={async (nextUser) => {
          setCurrentUser(nextUser);
          setPendingCraftSlot(null);
          await replaceObjects([]);
          setObjectCategories([]);
          await Promise.all([
            loadObjects({ suppressRecoverableError: true }),
            loadObjectCategories({ suppressRecoverableError: true }),
            loadLoadouts({ suppressRecoverableError: true })
          ]);
        }}
        onToast={notify}
      />
    );
  } else if (activeTab === "admin" && user.is_admin) {
    sidePanel = <AdminPanel onToast={notify} />;
  }

  const staminaReserveText = `储备 ${user.stamina_reserve}/${user.stamina_reserve_max}`;
  const staminaCountdown =
    user.stamina < user.stamina_max
      ? nextStaminaAt
        ? formatCompactCountdown((nextStaminaAt - now) / 1000)
        : "--:--"
      : user.stamina_reserve < user.stamina_reserve_max
        ? nextStaminaReserveAt
          ? `${staminaReserveText} · ${formatCompactCountdown((nextStaminaReserveAt - now) / 1000)}`
          : `${staminaReserveText} · --:--`
        : "储备已满";
  const showMobileFeaturePage = isNarrowViewport && activeTab !== "craft" && sidePanel !== null && sidePanel !== undefined;
  const activeObjectCardScale = isNarrowViewport ? mobileObjectCardScale : desktopObjectCardScale;

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-block">
          <div className="brand-mark">HC</div>
          <div className="brand-copy">
            <h1>HeroCraft</h1>
            <p>{user.nickname}</p>
          </div>
        </div>
        <div className="top-actions">
          <span className="chance-pill"><Gift size={16} /> {user.diamonds}</span>
          <span className="chance-pill"><Lamp size={16} /> {user.wish_points}</span>
          <span className="chance-pill stamina-pill">
            <FlaskConical size={16} />
            <span className="stamina-values">
              <span>{user.stamina}/{user.stamina_max}</span>
              {user.stamina_reserve > 0 && <span className="stamina-reserve-desktop">+{user.stamina_reserve}</span>}
              <span className="stamina-reserve-mobile">{user.stamina_reserve}/{user.stamina_reserve_max}</span>
            </span>
            <small>{staminaCountdown}</small>
          </span>
          <span className="chance-pill"><Gamepad2 size={16} /> {user.battle_chances}</span>
          <a
            className="qq-link-button"
            href="https://qm.qq.com/q/C8R9N6QxZm"
            target="_blank"
            rel="noreferrer"
            title="加入 QQ 群"
            aria-label="加入 QQ 群"
          >
            <svg className="qq-penguin-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
              <path d={siQq.path} />
            </svg>
          </a>
          <button className="icon-button" onClick={handleLogout} title="退出登录" aria-label="退出登录">
            <LogOut size={19} />
          </button>
        </div>
      </header>

      <nav className="nav-rail">
        {(user.is_admin ? [...navItems, { tab: "admin" as Tab, label: "后台", icon: Boxes }] : navItems).map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.tab}
              className={activeTab === item.tab ? "nav-item active" : "nav-item"}
              onClick={() => setActiveTab(item.tab)}
            >
              <Icon size={19} />
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>

      <main className={showMobileFeaturePage ? "workspace mobile-workspace" : "workspace"}>
        <div className={showMobileFeaturePage ? "craft-panel-preserve mobile-hidden" : "craft-panel-preserve"}>
          {activeTab === "speedrun" ? (
            <SpeedrunPanel
              user={user}
              objects={objects}
              onObjectsChanged={replaceObjects}
              onUserChanged={refreshUser}
              onToast={notify}
            />
          ) : (
            <CraftPanel
              active={!showMobileFeaturePage}
              user={user}
              objects={objects}
              objectCategories={objectCategories}
              onObjectsChanged={replaceObjects}
              onObjectUpsert={upsertObject}
              onObjectsRefresh={loadObjects}
              onObjectCategoriesChanged={setObjectCategories}
              onObjectCategoriesRefresh={loadObjectCategories}
              onUserChanged={refreshUser}
              onLoadoutsRefresh={loadLoadouts}
              onToast={notify}
              isNarrowViewport={isNarrowViewport}
              objectCardScale={activeObjectCardScale}
              pendingCraftSlot={pendingCraftSlot}
              onPendingCraftSlotConsumed={() => setPendingCraftSlot(null)}
              sidePanel={activeTab === "craft" || showMobileFeaturePage ? null : sidePanel}
            />
          )}
        </div>
        {showMobileFeaturePage && (
          <section className="mobile-feature-page" aria-label="功能页面">
            {sidePanel}
          </section>
        )}
      </main>

      {notification && (
        <button className="toast" onClick={clearNotification}>
          {notification.message}
        </button>
      )}
    </div>
  );
}
