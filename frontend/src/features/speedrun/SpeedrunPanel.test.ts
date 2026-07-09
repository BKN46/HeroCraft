import { describe, expect, it } from "vitest";
import type { GameObject, SpeedrunStep } from "../../types";
import { previousSpeedrunState } from "./SpeedrunPanel";

function object(id: number): GameObject {
  return {
    id,
    name: `对象${id}`,
    emoji: "✨",
    type: "item",
    source: "llm",
    is_banned: false,
    created_at: "2026-07-08T00:00:00Z",
    category_ids: []
  };
}

function step(index: number, inventory: number[], token: string): SpeedrunStep {
  return {
    step_index: index,
    operation: "add",
    ingredient_a: object(1),
    ingredient_b: object(2),
    success: true,
    result: object(inventory[inventory.length - 1]),
    cached: false,
    new_discovery: true,
    first_discovery: false,
    step_token: token,
    inventory_object_ids: inventory
  };
}

describe("previousSpeedrunState", () => {
  it("returns null when there is no step to undo", () => {
    expect(previousSpeedrunState([], [1, 2, 3, 4])).toBeNull();
  });

  it("rewinds to the previous step token and inventory", () => {
    const result = previousSpeedrunState(
      [step(1, [1, 2, 3, 4, 5], "token-1"), step(2, [1, 2, 3, 4, 5, 6], "token-2")],
      [1, 2, 3, 4]
    );

    expect(result?.removed_step_index).toBe(2);
    expect(result?.previous_step_token).toBe("token-1");
    expect(result?.inventory_object_ids).toEqual([1, 2, 3, 4, 5]);
    expect(result?.steps).toHaveLength(1);
  });

  it("rewinds the first step back to the initial objects", () => {
    const result = previousSpeedrunState([step(1, [1, 2, 3, 4, 5], "token-1")], [1, 2, 3, 4]);

    expect(result?.removed_step_index).toBe(1);
    expect(result?.previous_step_token).toBeNull();
    expect(result?.inventory_object_ids).toEqual([1, 2, 3, 4]);
    expect(result?.steps).toEqual([]);
  });
});
