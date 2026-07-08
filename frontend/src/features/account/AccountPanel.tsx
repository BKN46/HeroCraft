import { KeyRound, RotateCcw, Save } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { api } from "../../api";
import { DESKTOP_OBJECT_CARD_SCALE_STORAGE_KEY, MAX_OBJECT_CARD_SCALE, MIN_OBJECT_CARD_SCALE, MOBILE_OBJECT_CARD_SCALE_STORAGE_KEY, clamp, eloPairText, errorText, rankedBackgrounds } from "../../shared/common";
import type { User } from "../../types";

export function AccountPanel({
  user,
  mobileObjectCardScale,
  desktopObjectCardScale,
  onMobileObjectCardScaleChanged,
  onDesktopObjectCardScaleChanged,
  onUserChanged,
  onObjectsReset,
  onToast
}: {
  user: User;
  mobileObjectCardScale: number;
  desktopObjectCardScale: number;
  onMobileObjectCardScaleChanged: (scale: number) => void;
  onDesktopObjectCardScaleChanged: (scale: number) => void;
  onUserChanged: (user: User) => void;
  onObjectsReset: (user: User) => Promise<void> | void;
  onToast: (message: string) => void;
}) {
  const [nickname, setNickname] = useState(user.nickname);
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [profileError, setProfileError] = useState("");
  const [passwordError, setPasswordError] = useState("");
  const [gamePreferenceError, setGamePreferenceError] = useState("");
  const [resetError, setResetError] = useState("");
  const [profileLoading, setProfileLoading] = useState(false);
  const [passwordLoading, setPasswordLoading] = useState(false);
  const [gamePreferenceLoading, setGamePreferenceLoading] = useState(false);
  const [resetLoading, setResetLoading] = useState(false);

  useEffect(() => {
    setNickname(user.nickname);
  }, [user.nickname]);

  async function submitProfile(event: FormEvent) {
    event.preventDefault();
    setProfileError("");
    setProfileLoading(true);
    try {
      const response = await api.updateProfile(nickname);
      onUserChanged(response.user);
      onToast("昵称已更新");
    } catch (err) {
      setProfileError(errorText(err));
    } finally {
      setProfileLoading(false);
    }
  }

  async function submitPassword(event: FormEvent) {
    event.preventDefault();
    setPasswordError("");
    if (newPassword !== confirmPassword) {
      setPasswordError("两次输入的新密码不一致");
      return;
    }
    setPasswordLoading(true);
    try {
      await api.changePassword(oldPassword, newPassword);
      setOldPassword("");
      setNewPassword("");
      setConfirmPassword("");
      onToast("密码已更新");
    } catch (err) {
      setPasswordError(errorText(err));
    } finally {
      setPasswordLoading(false);
    }
  }

  async function resetObjectProgress() {
    setResetError("");
    const confirmed = window.confirm("重置对象进度后仅保留水、火、土、风，阵容、分类和广场展示也会清空。体力、对战次数、ELO和钻石不变。确定继续？");
    if (!confirmed) return;
    setResetLoading(true);
    try {
      const response = await api.resetObjects();
      await onObjectsReset(response.user);
      onToast("对象进度已重置");
    } catch (err) {
      setResetError(errorText(err));
    } finally {
      setResetLoading(false);
    }
  }

  function changeObjectCardScale(storageKey: string, onChanged: (scale: number) => void, rawValue: string) {
    const nextScale = clamp(Number(rawValue) / 100, MIN_OBJECT_CARD_SCALE, MAX_OBJECT_CARD_SCALE);
    onChanged(nextScale);
    try {
      window.localStorage.setItem(storageKey, String(nextScale));
    } catch {
      onToast("显示偏好保存失败");
    }
  }

  async function toggleCraftCategoryInheritance(enabled: boolean) {
    setGamePreferenceError("");
    setGamePreferenceLoading(true);
    try {
      const response = await api.updateProfile({ craft_category_inheritance_enabled: enabled });
      onUserChanged(response.user);
      onToast("游戏偏好已保存");
    } catch (err) {
      setGamePreferenceError(errorText(err));
    } finally {
      setGamePreferenceLoading(false);
    }
  }

  return (
    <section className="panel-column">
      <div className="section-heading">
        <h2>账号设置</h2>
      </div>
      <div className="account-grid">
        <form className="account-panel" onSubmit={submitProfile}>
          <h3>个人资料</h3>
          <label>
            登录名
            <input value={user.login} disabled />
          </label>
          <label>
            昵称
            <input
              value={nickname}
              onChange={(event) => setNickname(event.target.value)}
              minLength={2}
              maxLength={40}
              required
              disabled={profileLoading}
            />
          </label>
          <div className="account-stat-row">
            {rankedBackgrounds.map((background) => (
              <span key={background}>{eloPairText(user, background)}</span>
            ))}
            <span>钻石 {user.diamonds}</span>
            <span>许愿值 {user.wish_points}</span>
            <span>体力 {user.stamina}/{user.stamina_max} · 储备 {user.stamina_reserve}/{user.stamina_reserve_max}</span>
            <span>战斗次数 {user.battle_chances}</span>
          </div>
          {profileError && <p className="form-error">{profileError}</p>}
          <button className="primary-button" disabled={profileLoading || nickname.trim() === user.nickname}>
            <Save size={18} />
            {profileLoading ? "保存中" : "保存资料"}
          </button>
        </form>

        <form className="account-panel" onSubmit={submitPassword}>
          <h3>修改密码</h3>
          <label>
            旧密码
            <input
              value={oldPassword}
              onChange={(event) => setOldPassword(event.target.value)}
              minLength={8}
              type="password"
              required
              disabled={passwordLoading}
            />
          </label>
          <label>
            新密码
            <input
              value={newPassword}
              onChange={(event) => setNewPassword(event.target.value)}
              minLength={8}
              type="password"
              required
              disabled={passwordLoading}
            />
          </label>
          <label>
            确认新密码
            <input
              value={confirmPassword}
              onChange={(event) => setConfirmPassword(event.target.value)}
              minLength={8}
              type="password"
              required
              disabled={passwordLoading}
            />
          </label>
          {passwordError && <p className="form-error">{passwordError}</p>}
          <button className="primary-button" disabled={passwordLoading}>
            <KeyRound size={18} />
            {passwordLoading ? "更新中" : "更新密码"}
          </button>
        </form>

        <section className="account-panel display-preferences-panel">
          <h3>显示偏好</h3>
          <label className="range-control">
            <span>移动端卡片大小</span>
            <input
              type="range"
              min="70"
              max="150"
              step="5"
              value={Math.round(mobileObjectCardScale * 100)}
              onChange={(event) =>
                changeObjectCardScale(MOBILE_OBJECT_CARD_SCALE_STORAGE_KEY, onMobileObjectCardScaleChanged, event.target.value)
              }
            />
            <strong>{Math.round(mobileObjectCardScale * 100)}%</strong>
          </label>
          <label className="range-control">
            <span>桌面端卡片大小</span>
            <input
              type="range"
              min="70"
              max="150"
              step="5"
              value={Math.round(desktopObjectCardScale * 100)}
              onChange={(event) =>
                changeObjectCardScale(DESKTOP_OBJECT_CARD_SCALE_STORAGE_KEY, onDesktopObjectCardScaleChanged, event.target.value)
              }
            />
            <strong>{Math.round(desktopObjectCardScale * 100)}%</strong>
          </label>
          <button
            className="text-button compact-action"
            onClick={() => {
              changeObjectCardScale(MOBILE_OBJECT_CARD_SCALE_STORAGE_KEY, onMobileObjectCardScaleChanged, "100");
              changeObjectCardScale(DESKTOP_OBJECT_CARD_SCALE_STORAGE_KEY, onDesktopObjectCardScaleChanged, "100");
            }}
          >
            重置显示偏好
          </button>
        </section>

        <section className="account-panel game-preferences-panel">
          <h3>游戏偏好</h3>
          <label className="checkbox-control">
            <input
              type="checkbox"
              checked={user.craft_category_inheritance_enabled !== false}
              disabled={gamePreferenceLoading}
              onChange={(event) => void toggleCraftCategoryInheritance(event.target.checked)}
            />
            <span>合成结果自动继承材料共同分类</span>
          </label>
          <p className="muted">两个材料同属某分类时，成功产物会自动加入该分类。</p>
          {gamePreferenceError && <p className="form-error">{gamePreferenceError}</p>}
        </section>

        <section className="account-panel">
          <h3>对象进度</h3>
          <div className="account-stat-row">
            <span>仓库 {user.object_storage_count}/{user.object_storage_limit}</span>
          </div>
          {resetError && <p className="form-error">{resetError}</p>}
          <button className="danger-button" onClick={() => void resetObjectProgress()} disabled={resetLoading}>
            <RotateCcw size={18} />
            {resetLoading ? "重置中" : "重置对象进度"}
          </button>
        </section>
      </div>
    </section>
  );
}
