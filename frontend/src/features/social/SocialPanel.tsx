import { Gem, Search, Trash2, UserMinus, Users, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../../api";
import { EmptyState, LoadingState, errorText } from "../../shared/common";
import type { BattleMode, BattlePaymentMethod, BattleScene, Friend, User } from "../../types";
import { battleResultLabel } from "../battle/BattlePanel";
import { SceneCarousel } from "../battle/SceneCarousel";

const FRIEND_LIMIT = 50;

export function SocialPanel({
  currentUser,
  onToast,
  onUserChanged
}: {
  currentUser: User;
  onToast: (message: string) => void;
  onUserChanged: () => Promise<void>;
}) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<Array<{ id: number; nickname: string }>>([]);
  const [friends, setFriends] = useState<Friend[]>([]);
  const [scenes, setScenes] = useState<BattleScene[]>([]);
  const [sceneId, setSceneId] = useState("casual");
  const [requests, setRequests] = useState<Array<{ id: number; from_user_id: number; from_nickname: string }>>([]);
  const [loading, setLoading] = useState(true);
  const [searching, setSearching] = useState(false);
  const [action, setAction] = useState("");
  const [error, setError] = useState("");

  async function reload() {
    setLoading(true);
    setError("");
    try {
      const [friendRows, incoming, sceneRows] = await Promise.all([api.friends(), api.incomingRequests(), api.battleScenes()]);
      setFriends(friendRows);
      setRequests(incoming);
      setScenes(sceneRows);
      if (!sceneRows.some((item) => item.id === sceneId)) {
        setSceneId(sceneRows[0]?.id ?? "casual");
      }
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    reload().catch((err) => {
      setError(errorText(err));
    });
  }, []);

  async function search() {
    setSearching(true);
    setError("");
    try {
      setResults(await api.searchFriends(q));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSearching(false);
    }
  }

  async function challenge(friend: Friend, mode: BattleMode, paymentMethod: BattlePaymentMethod = "chance") {
    const actionKey = `challenge-${friend.id}-${mode}-${paymentMethod}`;
    setAction(actionKey);
    try {
      const battle = await api.friendBattle(friend.id, mode, sceneId, paymentMethod);
      await onUserChanged().catch(() => undefined);
      if (paymentMethod === "diamonds") {
        onToast(
          `钻石切磋${battleResultLabel(battle)}：${battle.summary}（${battle.llm_total_tokens.toLocaleString()} tokens，${battle.diamond_cost} 钻石）`
        );
      } else {
        onToast(`切磋${battleResultLabel(battle)}：${battle.summary}`);
      }
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setAction("");
    }
  }

  async function deleteFriend(friend: Friend) {
    if (!window.confirm(`确定删除好友 ${friend.nickname} 吗？`)) {
      return;
    }
    setAction(`delete-${friend.id}`);
    try {
      await api.deleteFriend(friend.id);
      setFriends((items) => items.filter((item) => item.id !== friend.id));
      onToast("已删除好友");
    } catch (err) {
      onToast(errorText(err));
    } finally {
      setAction("");
    }
  }

  return (
    <section className="panel-column">
      <div className="section-heading">
        <h2>好友</h2>
        <div className="search-box compact">
          <Search size={17} />
          <input value={q} onChange={(event) => setQ(event.target.value)} placeholder="搜索昵称" aria-label="搜索好友昵称" />
          <button
            className="search-clear-button"
            onClick={() => setQ("")}
            disabled={!q}
            title="清空搜索"
            aria-label="清空搜索"
          >
            <Trash2 size={14} />
          </button>
          <button onClick={search} disabled={searching || !q.trim()}>{searching ? "查找中" : "查找"}</button>
        </div>
      </div>
      {error && <p className="form-error">{error}</p>}
      {loading && <LoadingState label="读取好友" />}
      <SceneCarousel scenes={scenes} selectedId={sceneId} onSelect={setSceneId} />
      <div className="social-grid">
        <section>
          <h3>搜索结果</h3>
          {!searching && q.trim() && !results.length && <EmptyState text="没有搜索结果" />}
          {results.map((item) => (
            <article className="friend-row" key={item.id}>
              <span>{item.nickname}</span>
              <button
                className="icon-text-button"
                onClick={async () => {
                  setAction(`add-${item.id}`);
                  try {
                    await api.sendFriendRequest(item.id);
                    onToast("申请已发送");
                  } catch (err) {
                    onToast(errorText(err));
                  } finally {
                    setAction("");
                  }
                }}
                disabled={!!action || friends.length >= FRIEND_LIMIT}
                title={friends.length >= FRIEND_LIMIT ? `好友数量已达上限（${FRIEND_LIMIT}人）` : "发送好友申请"}
              >
                <Users size={16} />
                {action === `add-${item.id}` ? "发送中" : "添加"}
              </button>
            </article>
          ))}
        </section>
        <section>
          <h3>好友列表（{friends.length}/{FRIEND_LIMIT}）</h3>
          {!loading && !friends.length && <EmptyState text="暂无好友" />}
          {friends.map((friend) => (
            <article className="friend-row" key={friend.id}>
              <span>{friend.nickname}</span>
              <div className="friend-actions">
                <button className="icon-text-button" onClick={() => challenge(friend, "solo")} disabled={!!action}>
                  {action === `challenge-${friend.id}-solo-chance` ? "切磋中" : "Solo"}
                </button>
                <button className="icon-text-button" onClick={() => challenge(friend, "team")} disabled={!!action}>
                  {action === `challenge-${friend.id}-team-chance` ? "切磋中" : "小队"}
                </button>
                <button
                  className="icon-text-button"
                  onClick={() => challenge(friend, "solo", "diamonds")}
                  disabled={!!action || currentUser.diamonds < 100}
                  title={currentUser.diamonds < 100 ? "至少需要100钻石" : "使用钻石挑战 Solo"}
                >
                  <Gem size={15} />
                  {action === `challenge-${friend.id}-solo-diamonds` ? "切磋中" : "钻石Solo"}
                </button>
                <button
                  className="icon-text-button"
                  onClick={() => challenge(friend, "team", "diamonds")}
                  disabled={!!action || currentUser.diamonds < 100}
                  title={currentUser.diamonds < 100 ? "至少需要100钻石" : "使用钻石挑战小队"}
                >
                  <Gem size={15} />
                  {action === `challenge-${friend.id}-team-diamonds` ? "切磋中" : "钻石小队"}
                </button>
                <button
                  className="icon-button"
                  onClick={() => deleteFriend(friend)}
                  disabled={!!action}
                  title={`删除好友 ${friend.nickname}`}
                  aria-label={`删除好友 ${friend.nickname}`}
                >
                  <UserMinus size={18} />
                </button>
              </div>
            </article>
          ))}
        </section>
        <section>
          <h3>申请</h3>
          {!loading && !requests.length && <EmptyState text="暂无申请" />}
          {requests.map((request) => (
            <article className="friend-row" key={request.id}>
              <span>{request.from_nickname}</span>
              <button
                className="icon-text-button"
                onClick={async () => {
                  setAction(`accept-${request.id}`);
                  try {
                    await api.acceptFriend(request.id);
                    await reload();
                  } catch (err) {
                    onToast(errorText(err));
                  } finally {
                    setAction("");
                  }
                }}
                disabled={!!action || friends.length >= FRIEND_LIMIT}
                title={friends.length >= FRIEND_LIMIT ? `好友数量已达上限（${FRIEND_LIMIT}人）` : "通过好友申请"}
              >
                {action === `accept-${request.id}` ? "处理中" : "通过"}
              </button>
              <button
                className="icon-button"
                onClick={async () => {
                  setAction(`reject-${request.id}`);
                  try {
                    await api.rejectFriend(request.id);
                    await reload();
                  } catch (err) {
                    onToast(errorText(err));
                  } finally {
                    setAction("");
                  }
                }}
                aria-label="拒绝"
                disabled={!!action}
              >
                <X size={18} />
              </button>
            </article>
          ))}
        </section>
      </div>
    </section>
  );
}
