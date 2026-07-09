import { describe, expect, it } from "vitest";
import { matchingObjects, parseTargetNames } from "./BountyPanel";
import type { Bounty, GameObject } from "../../types";

function object(id: number, name: string, is_banned = false): GameObject {
  return {
    id,
    name,
    emoji: "🎯",
    type: "item",
    source: "llm",
    is_banned,
    created_at: "2026-07-08T00:00:00Z",
    category_ids: []
  };
}

describe("BountyPanel helpers", () => {
  it("parses target chips from multiline and comma input", () => {
    expect(parseTargetNames("龙\n凤，龙, 麒麟 ,  ")).toEqual(["龙", "凤", "麒麟"]);
    expect(parseTargetNames("一,二,三,四,五,六")).toEqual(["一", "二", "三", "四", "五"]);
  });

  it("finds exact usable object matches for a bounty", () => {
    const bounty: Bounty = {
      id: 1,
      publisher_user_id: 1,
      publisher_nickname: "发布者",
      status: "active",
      target_names: ["龙", "凤"],
      reward_diamonds: 500,
      payout_diamonds: 400,
      created_at: "2026-07-08T00:00:00Z",
      updated_at: "2026-07-08T00:00:00Z"
    };
    expect(matchingObjects([object(1, "龙"), object(2, "龙王"), object(3, "凤", true)], bounty).map((item) => item.name)).toEqual(["龙"]);
  });
});
