import { useEffect, useState } from "react";
import { api } from "../../api";
import { EmptyState, LoadingState, errorText } from "../../shared/common";
import type { Battle, Message } from "../../types";
import { BattleSnapshotView, BattleTrophyNotice, battleResultLabel } from "../battle/BattlePanel";

export function MessagesPanel() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [selectedBattle, setSelectedBattle] = useState<Battle | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [openingId, setOpeningId] = useState<number | null>(null);
  useEffect(() => {
    let alive = true;
    api
      .messages()
      .then((rows) => {
        if (alive) setMessages(rows);
      })
      .catch((err) => {
        if (alive) setError(errorText(err));
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  async function openMessage(message: Message) {
    setOpeningId(message.id);
    setError("");
    try {
      await api.markMessageRead(message.id);
      setMessages((items) => items.map((item) => (item.id === message.id ? { ...item, read: true } : item)));
      if (message.related_battle_id) {
        setSelectedBattle(await api.battleDetail(message.related_battle_id));
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setOpeningId(null);
    }
  }

  return (
    <section className="panel-column">
      <div className="section-heading">
        <h2>消息</h2>
      </div>
      {loading && <LoadingState label="读取消息" />}
      {error && <p className="form-error">{error}</p>}
      <div className="message-list">
        {!loading && !messages.length && <EmptyState text="暂无消息" />}
        {messages.map((message) => (
          <article className={message.read ? "message-row" : "message-row unread"} key={message.id}>
            <button className="message-button" onClick={() => openMessage(message)} disabled={openingId !== null}>
              <strong>{openingId === message.id ? "打开中" : message.title}</strong>
            </button>
            <p>{message.body}</p>
            <small>{new Date(message.created_at).toLocaleString()}</small>
          </article>
        ))}
      </div>
      {selectedBattle && (
        <article className="battle-result">
          <h3>战斗 #{selectedBattle.id} · {battleResultLabel(selectedBattle)}</h3>
          <p>{selectedBattle.environment} · {selectedBattle.weather}</p>
          <p>{selectedBattle.summary}</p>
          {selectedBattle.llm_latency_ms != null && <p className="muted">判定耗时 {selectedBattle.llm_latency_ms}ms</p>}
          <BattleTrophyNotice battle={selectedBattle} />
          <div className="battle-snapshots">
            <BattleSnapshotView title="挑战方" snapshot={selectedBattle.attacker_snapshot} />
            <BattleSnapshotView title="防守方" snapshot={selectedBattle.defender_snapshot} />
          </div>
        </article>
      )}
    </section>
  );
}
