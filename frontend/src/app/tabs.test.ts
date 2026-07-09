import { describe, expect, it } from "vitest";
import { hashForTab, tabFromHash } from "./tabs";

describe("tab routing helpers", () => {
  it("parses known hash tabs", () => {
    expect(tabFromHash("#/plaza", false)).toBe("plaza");
    expect(tabFromHash("#/bounties", false)).toBe("bounties");
    expect(tabFromHash("#/speedrun", false)).toBe("speedrun");
    expect(tabFromHash("#/battle", false)).toBe("battle");
  });

  it("falls back for unknown or unauthorized tabs", () => {
    expect(tabFromHash("#/missing", true)).toBe("craft");
    expect(tabFromHash("#/admin", false)).toBe("craft");
    expect(tabFromHash("#/admin", true)).toBe("admin");
  });

  it("formats tab hashes", () => {
    expect(hashForTab("speedrun")).toBe("#/speedrun");
  });
});
