import { Lamp, LoaderCircle, Sparkles } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { errorText, typeLabels } from "../../shared/common";
import type { GameObject, User, WishLampResponse } from "../../types";

const WISH_LAMP_COST = 200;

export function WishingLampPanel({
  currentUser,
  onObjectReceived,
  onObjectsRefresh,
  onUserPatched,
  onUserRefresh,
  onToast
}: {
  currentUser: User;
  onObjectReceived: (object: GameObject) => Promise<void>;
  onObjectsRefresh: () => Promise<void>;
  onUserPatched: (patch: Partial<User>) => void;
  onUserRefresh: () => Promise<void>;
  onToast: (message: string) => void;
}) {
  const [wish, setWish] = useState("");
  const [wishing, setWishing] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<WishLampResponse | null>(null);
  const resultRef = useRef<HTMLElement | null>(null);
  const normalizedWish = wish.trim();
  const remaining = Math.max(0, WISH_LAMP_COST - currentUser.wish_points);
  const disabled = wishing || !normalizedWish || normalizedWish.length > 20 || currentUser.wish_points < WISH_LAMP_COST;

  useEffect(() => {
    if (!result) return;
    window.requestAnimationFrame(() => {
      resultRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    });
  }, [result]);

  async function submitWish(event: FormEvent) {
    event.preventDefault();
    if (disabled) return;
    setWishing(true);
    setError("");
    try {
      const response = await api.wish(normalizedWish);
      setResult(response);
      setWish("");
      onUserPatched({
        wish_points: response.wish_points,
        object_storage_count: Math.min(currentUser.object_storage_count + 1, currentUser.object_storage_limit)
      });
      try {
        await onObjectReceived(response.object);
      } catch {
        void onObjectsRefresh().catch(() => undefined);
      }
      onToast(`已获得对象：${response.object.emoji} ${response.object.name}`);
      void onObjectsRefresh().catch(() => undefined);
      void onUserRefresh().catch(() => undefined);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setWishing(false);
    }
  }

  return (
    <section className="panel-column lamp-panel">
      <div className="section-heading">
        <h2>神灯</h2>
      </div>
      <section className="wallet-panel lamp-console">
        <div className="wallet-heading">
          <div>
            <h3><Lamp size={18} /> 许愿</h3>
            <p className="muted">每次消耗 200 许愿值，神灯会尝试满足你的愿望。</p>
          </div>
        </div>
        <div className="wallet-stats">
          <span><strong>{currentUser.wish_points}</strong> 许愿值</span>
          <span><strong>{WISH_LAMP_COST}</strong> 本次消耗</span>
          <span><strong>{currentUser.object_storage_count}/{currentUser.object_storage_limit}</strong> 对象库</span>
        </div>
        <form className="lamp-form" onSubmit={submitWish}>
          <label>
            愿望
            <textarea
              value={wish}
              maxLength={20}
              onChange={(event) => setWish(event.target.value)}
              placeholder="20 字以内"
              aria-label="神灯愿望"
            />
          </label>
          <div className="wallet-exchange-footer">
            <span>{normalizedWish.length}/20</span>
            <button className="primary-button" disabled={disabled}>
              {wishing ? <LoaderCircle size={18} className="spin-icon" /> : <Sparkles size={18} />}
              {wishing ? "许愿中" : remaining > 0 ? `还差 ${remaining}` : "许愿"}
            </button>
          </div>
        </form>
        {error && <p className="form-error">{error}</p>}
      </section>
      {result && (
        <section className="lamp-result" ref={resultRef}>
          <div className="lamp-result-heading">
            <Sparkles size={18} />
            <h3>获得对象</h3>
          </div>
          <div className="result-strip success">
            <strong>{result.object.emoji} {result.object.name}</strong>
            <span>{typeLabels[result.object.type]}</span>
          </div>
          {result.object.description && <p>{result.object.description}</p>}
          {result.object.character_summary && <p>{result.object.character_summary}</p>}
          {result.object.background && <p>背景：{result.object.background}</p>}
          {result.object.specialty && <p>特长：{result.object.specialty}</p>}
          {result.object.weakness && <p>弱点：{result.object.weakness}</p>}
          <p className="muted">扭曲：{result.twist_note}</p>
        </section>
      )}
    </section>
  );
}
