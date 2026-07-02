import { CircleUserRound } from "lucide-react";
import { type FormEvent, useState } from "react";
import { api } from "../../api";
import { errorText } from "../../shared/common";
import type { User } from "../../types";

export function AuthScreen({ onAuthed }: { onAuthed: (user: User) => void | Promise<void> }) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [login, setLogin] = useState("");
  const [nickname, setNickname] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      const response =
        mode === "register" ? await api.register(login, nickname, password) : await api.login(login, password);
      await onAuthed(response.user);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="auth-shell">
      <section className="auth-panel">
        <div className="auth-visual">
          <span>💧</span>
          <span>🔥</span>
          <span>🪨</span>
          <span>🌬️</span>
        </div>
        <h1>HeroCraft</h1>
        <form onSubmit={submit} className="auth-form">
          <label>
            登录名
            <input value={login} onChange={(event) => setLogin(event.target.value)} minLength={3} required disabled={loading} />
          </label>
          {mode === "register" && (
            <label>
              昵称
              <input value={nickname} onChange={(event) => setNickname(event.target.value)} minLength={2} required disabled={loading} />
            </label>
          )}
          <label>
            密码
            <input
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              minLength={8}
              type="password"
              required
              disabled={loading}
            />
          </label>
          {error && <p className="form-error">{error}</p>}
          <button className="primary-button" disabled={loading}>
            <CircleUserRound size={18} />
            {loading ? "处理中" : mode === "register" ? "注册" : "登录"}
          </button>
        </form>
        <button className="text-button" onClick={() => setMode(mode === "login" ? "register" : "login")} disabled={loading}>
          {mode === "login" ? "创建账号" : "返回登录"}
        </button>
      </section>
    </div>
  );
}

