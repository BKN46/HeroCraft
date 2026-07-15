import { Archive, ArchiveRestore, Gem, Pencil, Plus, Save, X } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { api } from "../../api";
import { EmptyState, LoadingState, errorText, formatUtc8DateTime } from "../../shared/common";
import type { CustomBattleScene, CustomBattleScenePayload } from "../../types";

const EMPTY_FORM: CustomBattleScenePayload = { icon: "⚔️", title: "", description: "" };

function statusLabel(status: CustomBattleScene["status"]) {
  if (status === "active") return "公开中";
  if (status === "archived") return "已归档";
  return "管理员下架";
}

export function SceneWorkshop({
  diamonds,
  onClose,
  onChanged,
  onUserChanged
}: {
  diamonds: number;
  onClose: () => void;
  onChanged: () => Promise<void>;
  onUserChanged: () => Promise<void>;
}) {
  const [scenes, setScenes] = useState<CustomBattleScene[]>([]);
  const [form, setForm] = useState<CustomBattleScenePayload>(EMPTY_FORM);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [action, setAction] = useState("");
  const [error, setError] = useState("");
  const editingScene = scenes.find((scene) => scene.id === editingId);
  const descriptionOnlyEdit = editingScene?.in_description_edit_window ?? false;

  async function loadMine() {
    setLoading(true);
    try {
      setScenes(await api.myBattleScenes());
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadMine();
  }, []);

  function beginEdit(scene: CustomBattleScene) {
    setEditingId(scene.id);
    setForm({ icon: scene.icon, title: scene.title, description: scene.description });
    setError("");
  }

  function resetForm() {
    setEditingId(null);
    setForm(EMPTY_FORM);
    setError("");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const key = editingId ? `edit:${editingId}` : "create";
    setAction(key);
    setError("");
    try {
      if (editingId) {
        await api.updateCustomBattleScene(editingId, form);
      } else {
        await api.createCustomBattleScene(form);
      }
      resetForm();
      await Promise.all([loadMine(), onChanged(), onUserChanged()]);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setAction("");
    }
  }

  async function mutate(scene: CustomBattleScene, operation: "archive" | "restore") {
    if (operation === "archive" && !window.confirm(`确认归档“${scene.title}”？创建费用不会退还。`)) return;
    setAction(`${operation}:${scene.id}`);
    setError("");
    try {
      if (operation === "archive") await api.archiveCustomBattleScene(scene.id);
      else await api.restoreCustomBattleScene(scene.id);
      await Promise.all([loadMine(), onChanged()]);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setAction("");
    }
  }

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section className="scene-workshop-dialog" role="dialog" aria-modal="true" aria-labelledby="scene-workshop-title">
        <div className="section-heading">
          <div>
            <h3 id="scene-workshop-title">场景工坊</h3>
            <p className="muted"><Gem size={14} /> 创建消耗 5000 钻石 · 当前 {diamonds}</p>
          </div>
          <button className="icon-button" onClick={onClose} title="关闭场景工坊" aria-label="关闭场景工坊"><X size={18} /></button>
        </div>
        <div className="scene-workshop-body">
          <form className="scene-workshop-form" onSubmit={submit}>
            <div className="section-heading">
              <h4>{descriptionOnlyEdit ? "调试场景描述" : editingId ? "修改场景" : "创建场景"}</h4>
              {editingId && <button className="text-button" type="button" onClick={resetForm}>取消修改</button>}
            </div>
            <label>Emoji<input value={form.icon} onChange={(event) => setForm({ ...form, icon: event.target.value })} maxLength={16} disabled={descriptionOnlyEdit} required /></label>
            <label>标题<input value={form.title} onChange={(event) => setForm({ ...form, title: event.target.value })} minLength={2} maxLength={40} disabled={descriptionOnlyEdit} required /></label>
            <label>场景描述<textarea value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} minLength={20} maxLength={300} rows={6} required /></label>
            <button className="primary-button" disabled={!!action || (!editingId && diamonds < 5000)}>
              {editingId ? <Save size={17} /> : <Plus size={17} />}
              {action === (editingId ? `edit:${editingId}` : "create") ? "审核中" : editingId ? "审核并保存" : "支付并创建"}
            </button>
          </form>
          <div className="scene-workshop-list">
            <div className="section-heading"><h4>我的场景</h4></div>
            {loading && <LoadingState label="读取自定义场景" />}
            {!loading && !scenes.length && <EmptyState text="还没有自定义场景" />}
            {scenes.map((scene) => (
              <article className="scene-workshop-row" key={scene.id}>
                <div>
                  <strong>{scene.icon} {scene.title}</strong>
                  <span className={`status-pill ${scene.status === "admin_disabled" ? "danger" : ""}`}>{statusLabel(scene.status)}</span>
                </div>
                <p>{scene.description}</p>
                <small>
                  版本 {scene.revision} · 热度 {scene.heat}人 · {scene.in_description_edit_window
                    ? `描述调试期至 ${formatUtc8DateTime(scene.description_edit_window_ends_at)}`
                    : `下次可修改 ${formatUtc8DateTime(scene.next_edit_at)}`}
                </small>
                {scene.admin_disabled_reason && <p className="form-error">下架原因：{scene.admin_disabled_reason}</p>}
                <div className="action-row compact-actions">
                  <button type="button" onClick={() => beginEdit(scene)} disabled={!!action || !scene.can_edit} title={!scene.can_edit ? "修改冷却中" : scene.in_description_edit_window ? "调试场景描述" : "修改场景"}>
                    <Pencil size={15} /> {scene.in_description_edit_window ? "调试描述" : "修改"}
                  </button>
                  {scene.status === "active" && <button type="button" onClick={() => void mutate(scene, "archive")} disabled={!!action}><Archive size={15} /> 归档</button>}
                  {scene.status === "archived" && <button type="button" onClick={() => void mutate(scene, "restore")} disabled={!!action || !scene.can_restore}><ArchiveRestore size={15} /> 恢复</button>}
                </div>
              </article>
            ))}
          </div>
        </div>
        {error && <p className="form-error">{error}</p>}
      </section>
    </div>
  );
}
