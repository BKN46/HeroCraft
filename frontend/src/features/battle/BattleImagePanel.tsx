import { Download, Image as ImageIcon, Maximize2, Palette, RefreshCcw, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../../api";
import { errorText, formatUtc8DateTime } from "../../shared/common";
import type { Battle, BattleImageGeneration } from "../../types";

const BATTLE_IMAGE_COST = 500;
const POLL_INTERVAL_MS = 2000;
export const BATTLE_IMAGE_STYLE_STORAGE_KEY = "herocraft_battle_image_style_prompt_v1";
export const BATTLE_IMAGE_STYLE_PROMPT_MAX_LENGTH = 1000;
export const BATTLE_IMAGE_STYLE_PRESETS = [
  {
    id: "default",
    label: "默认",
    prompt: "高品质游戏战斗插画风格，电影感构图，色彩鲜明，光影有层次，细节丰富，兼具史诗感与轻松趣味。"
  },
  {
    id: "photo",
    label: "写实照片",
    prompt: "写实照片风格，真实材质、自然光影、电影级动作摄影、可信景深与镜头质感。"
  },
  {
    id: "four-panel",
    label: "四格",
    prompt: "无文字四格漫画风格，2×2 连续分镜，清晰分格，统一人物造型，节奏由铺垫到反转收束。"
  },
  {
    id: "american-comic",
    label: "美漫",
    prompt: "美式超级英雄漫画风格，粗犷墨线、网点阴影、高饱和色彩、夸张透视和强烈动态构图。"
  }
] as const;

export const DEFAULT_BATTLE_IMAGE_STYLE_PROMPT = BATTLE_IMAGE_STYLE_PRESETS[0].prompt;

export function readBattleImageStylePrompt(): string {
  if (typeof window === "undefined") return DEFAULT_BATTLE_IMAGE_STYLE_PROMPT;
  try {
    const stored = window.localStorage.getItem(BATTLE_IMAGE_STYLE_STORAGE_KEY)?.trim() ?? "";
    if (!stored || stored.length > BATTLE_IMAGE_STYLE_PROMPT_MAX_LENGTH) return DEFAULT_BATTLE_IMAGE_STYLE_PROMPT;
    return stored;
  } catch {
    return DEFAULT_BATTLE_IMAGE_STYLE_PROMPT;
  }
}

export function writeBattleImageStylePrompt(prompt: string): boolean {
  if (typeof window === "undefined") return false;
  try {
    window.localStorage.setItem(BATTLE_IMAGE_STYLE_STORAGE_KEY, prompt);
    return true;
  } catch {
    return false;
  }
}

function requestToken() {
  if (typeof globalThis.crypto?.randomUUID === "function") return globalThis.crypto.randomUUID();
  return `${Date.now()}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;
}

export function versionedImageUrl(generation: BattleImageGeneration) {
  if (!generation.image_url) return "";
  const separator = generation.image_url.includes("?") ? "&" : "?";
  return `${generation.image_url}${separator}v=${generation.image_version}`;
}

export function battleImageShouldPoll(generation: BattleImageGeneration | null) {
  return generation?.status === "pending";
}

export function battleImageButtonLabel(generation: BattleImageGeneration | null, diamonds: number, busy = false) {
  if (busy || generation?.status === "pending") return "生成中";
  if (generation?.has_image) return "重新生成 · 500 钻石";
  if (diamonds < BATTLE_IMAGE_COST) return "钻石不足 · 需要 500";
  return "生成战斗图片 · 500 钻石";
}

export function BattleImagePanel({
  battle,
  diamonds,
  onUserChanged
}: {
  battle: Battle;
  diamonds: number;
  onUserChanged?: () => Promise<void>;
}) {
  const [generation, setGeneration] = useState<BattleImageGeneration | null>(battle.image_generation ?? null);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState("");
  const [imageFailed, setImageFailed] = useState(false);
  const [lightboxOpen, setLightboxOpen] = useState(false);
  const [styleDialogOpen, setStyleDialogOpen] = useState(false);
  const [stylePromptDraft, setStylePromptDraft] = useState<string>(DEFAULT_BATTLE_IMAGE_STYLE_PROMPT);

  useEffect(() => {
    setGeneration(battle.image_generation ?? null);
    setError("");
    setImageFailed(false);
    setLightboxOpen(false);
    setStyleDialogOpen(false);
  }, [battle.id, battle.image_generation]);

  useEffect(() => {
    setImageFailed(false);
  }, [generation?.image_url, generation?.image_version]);

  useEffect(() => {
    if (!styleDialogOpen || generating) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setStyleDialogOpen(false);
    };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [styleDialogOpen, generating]);

  useEffect(() => {
    if (!battleImageShouldPoll(generation)) return;
    let active = true;
    let timer: ReturnType<typeof globalThis.setTimeout> | undefined;

    const poll = async () => {
      try {
        const response = await api.battleImageGeneration(battle.id, { suppressRecoverableError: true });
        if (!active) return;
        setError("");
        setGeneration(response.image_generation);
        if (response.image_generation.status === "pending") {
          timer = globalThis.setTimeout(poll, POLL_INTERVAL_MS);
        } else {
          await onUserChanged?.();
        }
      } catch (err) {
        if (!active) return;
        setError(errorText(err));
        timer = globalThis.setTimeout(poll, POLL_INTERVAL_MS);
      }
    };

    timer = globalThis.setTimeout(poll, POLL_INTERVAL_MS);
    return () => {
      active = false;
      if (timer !== undefined) globalThis.clearTimeout(timer);
    };
  }, [battle.id, generation?.status, onUserChanged]);

  function openStyleDialog() {
    setStylePromptDraft(readBattleImageStylePrompt());
    setError("");
    setStyleDialogOpen(true);
  }

  function closeStyleDialog() {
    if (!generating) setStyleDialogOpen(false);
  }

  async function generate() {
    const stylePrompt = stylePromptDraft.trim();
    if (!stylePrompt) return;
    writeBattleImageStylePrompt(stylePrompt);
    setGenerating(true);
    setError("");
    try {
      const response = await api.generateBattleImage(battle.id, requestToken(), stylePrompt);
      setGeneration(response.image_generation);
      setStyleDialogOpen(false);
      await onUserChanged?.();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setGenerating(false);
    }
  }

  const imageUrl = generation ? versionedImageUrl(generation) : "";
  const pending = generation?.status === "pending";
  const insufficient = diamonds < BATTLE_IMAGE_COST;

  return (
    <section className="battle-image-panel" aria-label="战斗图片">
      <div className="battle-image-heading">
        <div>
          <h4>战斗画面</h4>
          {generation?.generated_at && <small>生成于 {formatUtc8DateTime(generation.generated_at)}</small>}
        </div>
        {generation?.has_image && imageUrl && (
          <div className="battle-image-tools">
            <button className="icon-button" type="button" onClick={() => setLightboxOpen(true)} title="放大战斗图片" aria-label="放大战斗图片">
              <Maximize2 size={16} />
            </button>
            <a className="icon-button" href={imageUrl} download={`herocraft-battle-${battle.id}.webp`} title="下载战斗图片" aria-label="下载战斗图片">
              <Download size={16} />
            </a>
          </div>
        )}
      </div>

      {generation?.has_image && imageUrl && (
        <button
          className="battle-image-preview"
          type="button"
          onClick={() => imageFailed ? setImageFailed(false) : setLightboxOpen(true)}
          aria-label={imageFailed ? "重新加载战斗图片" : "放大战斗图片"}
        >
          {!imageFailed ? (
            <img src={imageUrl} alt={`战斗 #${battle.id} 生成画面`} onError={() => setImageFailed(true)} />
          ) : (
            <span>图片加载失败，点击重试</span>
          )}
          {pending && <span className="battle-image-pending-overlay">新画面生成中</span>}
        </button>
      )}

      {!generation?.has_image && pending && (
        <div className="battle-image-loading" role="status">
          <RefreshCcw className="spin-icon" size={24} />
          <span>正在生成战斗画面</span>
        </div>
      )}

      {generation?.last_error && <p className="form-error battle-image-error">{generation.last_error}</p>}
      {error && <p className="form-error battle-image-error">{error}</p>}

      <button
        className="icon-text-button battle-image-generate"
        type="button"
        onClick={openStyleDialog}
        disabled={generating || pending || insufficient}
        title={insufficient ? "钻石不足" : generation?.has_image ? "重新生成战斗图片" : "生成战斗图片"}
      >
        {generation?.has_image ? <RefreshCcw size={16} /> : <ImageIcon size={16} />}
        {battleImageButtonLabel(generation, diamonds, generating)}
      </button>

      {styleDialogOpen && (
        <div className="modal-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && closeStyleDialog()}>
          <section
            className="confirm-dialog battle-image-style-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby={`battle-image-style-title-${battle.id}`}
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="confirm-dialog-header">
              <Palette size={20} />
              <h3 id={`battle-image-style-title-${battle.id}`}>
                {generation?.has_image ? "重新生成战斗图片" : "生成战斗图片"}
              </h3>
            </div>
            <div className="battle-image-style-presets" role="group" aria-label="图片风格预设">
              {BATTLE_IMAGE_STYLE_PRESETS.map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  className={stylePromptDraft === preset.prompt ? "active" : ""}
                  aria-pressed={stylePromptDraft === preset.prompt}
                  onClick={() => setStylePromptDraft(preset.prompt)}
                  disabled={generating}
                >
                  {preset.label}
                </button>
              ))}
            </div>
            <label className="dialog-field battle-image-style-field">
              <span>图片风格 System Prompt</span>
              <textarea
                autoFocus
                value={stylePromptDraft}
                onChange={(event) => setStylePromptDraft(event.target.value.slice(0, BATTLE_IMAGE_STYLE_PROMPT_MAX_LENGTH))}
                maxLength={BATTLE_IMAGE_STYLE_PROMPT_MAX_LENGTH}
                rows={6}
                disabled={generating}
                aria-label="图片风格 System Prompt"
              />
            </label>
            <div className="battle-image-style-meta">
              <span>{stylePromptDraft.length} / {BATTLE_IMAGE_STYLE_PROMPT_MAX_LENGTH}</span>
              <span>当前 {diamonds} 钻石</span>
            </div>
            <p className="battle-image-style-cost">
              本次消耗 500 钻石，生成失败自动退款{generation?.has_image ? "；新图成功前保留旧图。" : "。"}
            </p>
            {error && <p className="form-error battle-image-error">{error}</p>}
            <div className="confirm-dialog-actions">
              <button className="text-button" type="button" onClick={closeStyleDialog} disabled={generating}>
                取消
              </button>
              <button
                className="primary-button"
                type="button"
                onClick={() => void generate()}
                disabled={generating || !stylePromptDraft.trim()}
              >
                {generating && <RefreshCcw className="spin-icon" size={16} />}
                {generating ? "提交中" : "确认生成 · 500 钻石"}
              </button>
            </div>
          </section>
        </div>
      )}

      {lightboxOpen && imageUrl && (
        <div className="modal-backdrop battle-image-lightbox" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && setLightboxOpen(false)}>
          <section role="dialog" aria-modal="true" aria-label="战斗图片预览">
            <button className="icon-button" type="button" onClick={() => setLightboxOpen(false)} title="关闭图片预览" aria-label="关闭图片预览">
              <X size={19} />
            </button>
            <img src={imageUrl} alt={`战斗 #${battle.id} 生成画面大图`} />
          </section>
        </div>
      )}
    </section>
  );
}
