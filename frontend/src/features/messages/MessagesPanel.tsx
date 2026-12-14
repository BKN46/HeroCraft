import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { EmptyState, LoadingState, errorText } from "../../shared/common";
import type { Battle, Message, User } from "../../types";
import { BattleResultDetail } from "../battle/BattlePanel";

export function MessagesPanel({ currentUser, onUserChanged }: { currentUser: User; onUserChanged: () => Promise<void> }) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [expandedMessageId, setExpandedMessageId] = useState<number | null>(null);
  const [expandedBattle, setExpandedBattle] = useState<Battle | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [openingId, setOpeningId] = useState<number | null>(null);
  const openSequenceRef = useRef(0);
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
    if (expandedMessageId === message.id) {
      openSequenceRef.current += 1;
      setOpeningId(null);
      setExpandedMessageId(null);
      setExpandedBattle(null);
      return;
    }
    const openSequence = openSequenceRef.current + 1;
    openSequenceRef.current = openSequence;
    setOpeningId(message.id);
    setError("");
    try {
      setExpandedMessageId(null);
      setExpandedBattle(null);
      await api.markMessageRead(message.id);
      setMessages((items) => items.map((item) => (item.id === message.id ? { ...item, read: true } : item)));
      if (message.related_battle_id) {
        const battle = await api.battleDetail(message.related_battle_id);
        if (openSequenceRef.current !== openSequence) return;
        setExpandedMessageId(message.id);
        setExpandedBattle(battle);
      } else {
        if (openSequenceRef.current !== openSequence) return;
        setExpandedMessageId(null);
        setExpandedBattle(null);
      }
    } catch (err) {
      if (openSequenceRef.current !== openSequence) return;
      setExpandedMessageId(null);
      setExpandedBattle(null);
      setError(errorText(err));
    } finally {
      if (openSequenceRef.current === openSequence) {
        setOpeningId(null);
      }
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
          <article
            className={[
              "message-row",
              message.read ? "" : "unread",
              expandedMessageId === message.id ? "expanded" : ""
            ].filter(Boolean).join(" ")}
            key={message.id}
          >
            <button className="message-button" onClick={() => openMessage(message)} disabled={openingId === message.id}>
              <strong>{openingId === message.id ? "打开中" : message.title}</strong>
            </button>
            <p>{message.body}</p>
            <small>{new Date(message.created_at).toLocaleString()}</small>
            {expandedMessageId === message.id && expandedBattle && (
              <div className="message-battle-detail">
                <BattleResultDetail battle={expandedBattle} viewerId={currentUser.id} diamonds={currentUser.diamonds} onUserChanged={onUserChanged} />
              </div>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}
