import { describe, expect, it } from "vitest";
import type { CustomBattleScene } from "../../types";
import { filterAdminCustomScenes } from "./AdminPanel";

function scene(
  id: number,
  title: string,
  creator: string,
  status: CustomBattleScene["status"]
): CustomBattleScene {
  return {
    id: `custom-${id}`,
    icon: "⚔️",
    title,
    description: `${title}的场景说明`,
    kind: "strict",
    source: "custom",
    creator_user_id: id,
    creator_nickname: creator,
    heat: id,
    revision: 1,
    status,
    next_edit_at: "2026-07-13T00:00:00Z",
    description_edit_window_ends_at: "2026-07-14T00:00:00Z",
    in_description_edit_window: false,
    can_edit: true,
    can_restore: status === "archived",
    created_at: "2026-07-13T00:00:00Z",
    updated_at: "2026-07-13T00:00:00Z"
  };
}

describe("filterAdminCustomScenes", () => {
  const scenes = [
    scene(1, "熔岩擂台", "Alice", "active"),
    scene(2, "月面基地", "Bob", "archived"),
    scene(3, "雾都巷战", "Carol", "admin_disabled")
  ];

  it("filters scenes by moderation status", () => {
    expect(filterAdminCustomScenes(scenes, "admin_disabled", "")).toEqual([scenes[2]]);
  });

  it("searches by title, creator nickname, or scene id", () => {
    expect(filterAdminCustomScenes(scenes, "all", "月面")).toEqual([scenes[1]]);
    expect(filterAdminCustomScenes(scenes, "all", "alice")).toEqual([scenes[0]]);
    expect(filterAdminCustomScenes(scenes, "all", "CUSTOM-3")).toEqual([scenes[2]]);
  });

  it("combines status and query filters", () => {
    expect(filterAdminCustomScenes(scenes, "active", "bob")).toEqual([]);
  });
});
