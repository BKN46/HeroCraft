import { Search, Shield, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api, isAbortError, type ApiRequestOptions } from "../../api";
import { expectedLoadoutMembers, isLoadoutValid, loadoutValidationMessage, objectBanLabel } from "../../gameRules";
import { EmptyState, LoadingState, errorText, typeLabels } from "../../shared/common";
import type { BattleMode, BattleScene, GameObject, Loadout, LoadoutMember } from "../../types";
import { SceneCarousel } from "../battle/SceneCarousel";

type LoadoutPickerTarget = {
  memberIndex: number;
  kind: "creature" | "equipment";
  equipmentSlot?: 0 | 1;
} | null;

export function LoadoutPanel({
  objects,
  loadouts,
  loading,
  onLoadoutsRefresh,
  onLoadoutSaved,
  onToast
}: {
  objects: GameObject[];
  loadouts: Loadout[];
  loading: boolean;
  onLoadoutsRefresh: (options?: ApiRequestOptions) => Promise<void>;
  onLoadoutSaved: (loadout: Loadout) => void;
  onToast: (message: string) => void;
}) {
  const [mode, setMode] = useState<BattleMode>("solo");
  const [scenes, setScenes] = useState<BattleScene[]>([]);
  const [sceneId, setSceneId] = useState("casual");
  const [scenesLoading, setScenesLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [error, setError] = useState("");
  const [pickerTarget, setPickerTarget] = useState<LoadoutPickerTarget>(null);
  const [pickerQuery, setPickerQuery] = useState("");
  const creatures = objects.filter((item) => item.type === "creature");
  const equipment = objects.filter((item) => item.type === "equipment");
  const expected = expectedLoadoutMembers(mode);
  const selectedScene = scenes.find((item) => item.id === sceneId) ?? scenes[0] ?? null;
  const currentLoadout = loadouts.find((item) => item.mode === mode && item.scene_id === sceneId);
  const current = currentLoadout?.members ?? [];
  const [members, setMembers] = useState<LoadoutMember[]>([]);
  const loadoutValid = isLoadoutValid(mode, members, objects);

  useEffect(() => {
    const controller = new AbortController();
    setError("");
    onLoadoutsRefresh({ signal: controller.signal })
      .catch((err) => {
        if (!isAbortError(err)) setError(errorText(err));
      });
    return () => {
      controller.abort();
    };
  }, [onLoadoutsRefresh]);

  useEffect(() => {
    let alive = true;
    setScenesLoading(true);
    api
      .battleScenes()
      .then((rows) => {
        if (!alive) return;
        setScenes(rows);
        if (!rows.some((item) => item.id === sceneId)) {
          setSceneId(rows[0]?.id ?? "casual");
        }
      })
      .catch((err) => {
        if (alive) setError(errorText(err));
      })
      .finally(() => {
        if (alive) setScenesLoading(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    const existing = loadouts.find((item) => item.mode === mode && item.scene_id === sceneId)?.members ?? [];
    const normalized = Array.from({ length: expected }, (_, index) => existing[index] ?? { character_id: 0, equipment_ids: [] });
    setMembers(normalized);
  }, [loadouts, mode, sceneId, expected]);

  function updateMember(index: number, next: LoadoutMember) {
    setMembers((currentMembers) => currentMembers.map((member, idx) => (idx === index ? next : member)));
  }

  function objectById(id: number) {
    return objects.find((item) => item.id === id) ?? null;
  }

  function openPicker(nextTarget: LoadoutPickerTarget) {
    setPickerTarget((current) => {
      const same =
        current &&
        nextTarget &&
        current.memberIndex === nextTarget.memberIndex &&
        current.kind === nextTarget.kind &&
        current.equipmentSlot === nextTarget.equipmentSlot;
      return same ? null : nextTarget;
    });
    setPickerQuery("");
  }

  function selectCreature(memberIndex: number, creature: GameObject) {
    updateMember(memberIndex, { ...members[memberIndex], character_id: creature.id });
    setPickerTarget(null);
  }

  function selectEquipment(memberIndex: number, slot: 0 | 1, item: GameObject | null) {
    const ids = [...members[memberIndex].equipment_ids];
    if (item) {
      ids[slot] = item.id;
    } else {
      ids[slot] = 0;
    }
    updateMember(memberIndex, { ...members[memberIndex], equipment_ids: ids.filter(Boolean) });
    setPickerTarget(null);
  }

  async function save() {
    if (!loadoutValid) {
      setError(loadoutValidationMessage(mode, members, objects));
      return;
    }
    setSaving(true);
    setError("");
    try {
      const payload = members.map((member) => ({
        character_id: member.character_id,
        equipment_ids: member.equipment_ids.filter(Boolean)
      }));
      const response = await api.saveLoadout(mode, sceneId, payload);
      onLoadoutSaved(response);
      onToast(selectedScene?.kind === "strict" ? "阵容已通过审核并保存" : "阵容已保存");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSaving(false);
    }
  }

  async function clearLoadout() {
    if (!current.length || !selectedScene) return;
    const modeLabel = mode === "solo" ? "Solo" : "小队";
    if (
      !window.confirm(
        `确认清空“${selectedScene.title}”的${modeLabel}阵容？清空后其他玩家不能再匹配或挑战这套阵容，历史战斗不受影响。`
      )
    ) {
      return;
    }
    setClearing(true);
    setError("");
    try {
      await api.deleteLoadout(mode, sceneId);
      setPickerTarget(null);
      await onLoadoutsRefresh({ suppressRecoverableError: true });
      onToast(`${selectedScene.title}的${modeLabel}阵容已清空`);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setClearing(false);
    }
  }

  return (
    <section className="panel-column">
      <div className="section-heading">
        <h2>出战阵容</h2>
        <div className="segmented">
          <button className={mode === "solo" ? "active" : ""} onClick={() => setMode("solo")}>
            Solo
          </button>
          <button className={mode === "team" ? "active" : ""} onClick={() => setMode("team")}>
            小队
          </button>
        </div>
      </div>
      <SceneCarousel scenes={scenes} selectedId={sceneId} onSelect={setSceneId} />
      {(loading || scenesLoading) && <LoadingState label={scenesLoading ? "读取场景" : "读取阵容"} />}
      {error && <p className="form-error">{error}</p>}
      {!loading && !creatures.length && <EmptyState text="还没有可出战生物" />}
      <div className="loadout-grid">
        {members.map((member, index) => (
          <article className="loadout-card" key={`${sceneId}-${mode}-${index}`}>
            <h3>{mode === "solo" ? "Solo" : `成员 ${index + 1}`}</h3>
            <LoadoutSelectionButton
              label="生物"
              object={objectById(member.character_id)}
              placeholder="选择出战生物"
              onClick={() => openPicker({ memberIndex: index, kind: "creature" })}
            />
            <div className="loadout-equipment-row">
              {[0, 1].map((slot) => (
                <LoadoutSelectionButton
                  key={slot}
                  label={`装备 ${slot + 1}`}
                  object={objectById(member.equipment_ids[slot] || 0)}
                  placeholder="无装备"
                  onClick={() => openPicker({ memberIndex: index, kind: "equipment", equipmentSlot: slot as 0 | 1 })}
                />
              ))}
            </div>
            {pickerTarget?.memberIndex === index && (
              <LoadoutPicker
                target={pickerTarget}
                query={pickerQuery}
                onQueryChange={setPickerQuery}
                creatures={creatures}
                equipment={equipment}
                members={members}
                onSelectCreature={(creature) => selectCreature(index, creature)}
                onSelectEquipment={(item) => selectEquipment(index, pickerTarget.equipmentSlot ?? 0, item)}
                onClose={() => setPickerTarget(null)}
              />
            )}
          </article>
        ))}
      </div>
      <div className="action-row loadout-actions">
        <button className="primary-button" onClick={save} disabled={saving || clearing || loading || scenesLoading || !loadoutValid}>
          <Shield size={18} />
          {saving ? "保存中" : selectedScene?.kind === "strict" ? "审核并保存" : "保存阵容"}
        </button>
        <button
          className="danger-button subtle"
          onClick={() => void clearLoadout()}
          disabled={saving || clearing || loading || scenesLoading || !current.length}
        >
          <Trash2 size={17} />
          {clearing ? "清空中" : "清空当前阵容"}
        </button>
        <span className="muted">
          当前已保存：{current.length ? "是" : "否"} · {mode === "solo" ? "1 个生物" : "3 个不同生物"}
        </span>
        {currentLoadout?.review_reason && <span className="muted">{currentLoadout.review_reason}</span>}
      </div>
    </section>
  );
}

function LoadoutSelectionButton({
  label,
  object,
  placeholder,
  onClick
}: {
  label: string;
  object: GameObject | null;
  placeholder: string;
  onClick: () => void;
}) {
  return (
    <button className={[object ? "loadout-select-card filled" : "loadout-select-card", object?.is_banned ? "banned" : ""].filter(Boolean).join(" ")} onClick={onClick} type="button">
      <span className="loadout-select-label">{label}</span>
      <span className="loadout-select-main">
        <strong>{object ? `${object.emoji} ${object.name}` : placeholder}</strong>
        <small>{object ? (object.is_banned ? objectBanLabel(object) : [typeLabels[object.type], object.background].filter(Boolean).join(" · ")) : "点击选择"}</small>
      </span>
    </button>
  );
}

function LoadoutPicker({
  target,
  query,
  onQueryChange,
  creatures,
  equipment,
  members,
  onSelectCreature,
  onSelectEquipment,
  onClose
}: {
  target: NonNullable<LoadoutPickerTarget>;
  query: string;
  onQueryChange: (query: string) => void;
  creatures: GameObject[];
  equipment: GameObject[];
  members: LoadoutMember[];
  onSelectCreature: (object: GameObject) => void;
  onSelectEquipment: (object: GameObject | null) => void;
  onClose: () => void;
}) {
  const normalizedQuery = query.trim().toLowerCase();
  const selectedCreatureIds = new Set(
    members
      .map((member, index) => (index === target.memberIndex ? 0 : member.character_id))
      .filter(Boolean)
  );
  const options = (target.kind === "creature" ? creatures : equipment).filter((object) => {
    if (!normalizedQuery) return true;
    return `${object.name} ${object.description ?? ""} ${object.background ?? ""}`.toLowerCase().includes(normalizedQuery);
  });

  return (
    <div className="loadout-picker">
      <div className="loadout-picker-header">
        <div className="search-box compact">
          <Search size={15} />
          <input
            value={query}
            onChange={(event) => onQueryChange(event.target.value)}
            placeholder={target.kind === "creature" ? "搜索生物" : "搜索装备"}
            aria-label={target.kind === "creature" ? "搜索阵容生物" : "搜索阵容装备"}
          />
          <button
            className="search-clear-button"
            onClick={() => onQueryChange("")}
            disabled={!query}
            title="清空搜索"
            aria-label="清空搜索"
          >
            <Trash2 size={14} />
          </button>
        </div>
        <button className="icon-button" onClick={onClose} title="关闭选择器" aria-label="关闭选择器">
          <X size={16} />
        </button>
      </div>
      {target.kind === "equipment" && (
        <button className="loadout-option empty" onClick={() => onSelectEquipment(null)} type="button">
          卸下装备
        </button>
      )}
      <div className="loadout-option-list">
        {options.map((object) => {
          const disabled = object.is_banned || (target.kind === "creature" && selectedCreatureIds.has(object.id));
          return (
            <button
              key={object.id}
              className={disabled ? "loadout-option disabled" : "loadout-option"}
              onClick={() => {
                if (disabled) return;
                if (target.kind === "creature") {
                  onSelectCreature(object);
                } else {
                  onSelectEquipment(object);
                }
              }}
              disabled={disabled}
              type="button"
            >
              <span>{object.emoji}</span>
              <strong>{object.name}</strong>
              <small>{object.is_banned ? objectBanLabel(object) : disabled ? "已在小队中" : [typeLabels[object.type], object.background].filter(Boolean).join(" · ")}</small>
            </button>
          );
        })}
        {!options.length && <p className="muted">没有匹配对象</p>}
      </div>
    </div>
  );
}
