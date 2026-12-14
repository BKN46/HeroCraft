import { afterEach, describe, expect, it, vi } from "vitest";
import type { BattleImageGeneration } from "../../types";
import {
  BATTLE_IMAGE_STYLE_PRESETS,
  BATTLE_IMAGE_STYLE_PROMPT_MAX_LENGTH,
  BATTLE_IMAGE_STYLE_STORAGE_KEY,
  DEFAULT_BATTLE_IMAGE_STYLE_PROMPT,
  battleImageButtonLabel,
  battleImageShouldPoll,
  readBattleImageStylePrompt,
  versionedImageUrl,
  writeBattleImageStylePrompt
} from "./BattleImagePanel";

afterEach(() => {
  vi.unstubAllGlobals();
});

function generation(overrides: Partial<BattleImageGeneration> = {}): BattleImageGeneration {
  return {
    status: "ready",
    has_image: true,
    image_url: "/api/battle-images/test.webp",
    image_version: 2,
    cost_diamonds: 500,
    ...overrides
  };
}

describe("battle image display states", () => {
  it("shows paid generate and insufficient balance states", () => {
    expect(battleImageButtonLabel(null, 500)).toBe("生成战斗图片 · 500 钻石");
    expect(battleImageButtonLabel(null, 499)).toBe("钻石不足 · 需要 500");
  });

  it("keeps repaint and pending states distinct", () => {
    expect(battleImageButtonLabel(generation(), 500)).toBe("重新生成 · 500 钻石");
    expect(battleImageButtonLabel(generation({ status: "pending" }), 500)).toBe("生成中");
    expect(battleImageShouldPoll(generation({ status: "pending" }))).toBe(true);
    expect(battleImageShouldPoll(generation())).toBe(false);
  });

  it("cache-busts image urls with the persisted version", () => {
    expect(versionedImageUrl(generation())).toBe("/api/battle-images/test.webp?v=2");
  });

  it("provides the four stable style presets", () => {
    expect(BATTLE_IMAGE_STYLE_PRESETS.map((preset) => preset.label)).toEqual(["默认", "写实照片", "四格", "美漫"]);
    expect(DEFAULT_BATTLE_IMAGE_STYLE_PROMPT).toBe(BATTLE_IMAGE_STYLE_PRESETS[0].prompt);
    expect(BATTLE_IMAGE_STYLE_PRESETS.find((preset) => preset.id === "four-panel")?.prompt).toContain("2×2");
  });

  it("persists the confirmed style prompt and reads it on the next generation", () => {
    let stored: string | null = null;
    vi.stubGlobal("window", {
      localStorage: {
        getItem: vi.fn((key: string) => key === BATTLE_IMAGE_STYLE_STORAGE_KEY ? stored : null),
        setItem: vi.fn((_key: string, value: string) => { stored = value; })
      }
    });

    expect(readBattleImageStylePrompt()).toBe(DEFAULT_BATTLE_IMAGE_STYLE_PROMPT);
    expect(writeBattleImageStylePrompt("自定义水彩风格")).toBe(true);
    expect(readBattleImageStylePrompt()).toBe("自定义水彩风格");
  });

  it("falls back when local storage is invalid or unavailable", () => {
    vi.stubGlobal("window", {
      localStorage: {
        getItem: vi.fn(() => "风".repeat(BATTLE_IMAGE_STYLE_PROMPT_MAX_LENGTH + 1)),
        setItem: vi.fn(() => { throw new Error("storage unavailable"); })
      }
    });

    expect(readBattleImageStylePrompt()).toBe(DEFAULT_BATTLE_IMAGE_STYLE_PROMPT);
    expect(writeBattleImageStylePrompt("不会保存")).toBe(false);
  });
});
