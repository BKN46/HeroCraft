import { afterEach, describe, expect, it, vi } from "vitest";
import { DEFAULT_OBJECT_CARD_SCALE, formatUtc8DateTime, initialStoredScale, initialStoredWidth } from "./common";

function stubLocalStorage(values: Record<string, string | null>) {
  vi.stubGlobal("window", {
    localStorage: {
      getItem: vi.fn((key: string) => values[key] ?? null)
    }
  });
}

describe("stored display preferences", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("uses 100 percent card scale when no preference has been saved", () => {
    stubLocalStorage({});

    expect(initialStoredScale("missing_scale")).toBe(DEFAULT_OBJECT_CARD_SCALE);
  });

  it("uses width fallback when no preference has been saved", () => {
    stubLocalStorage({});

    expect(initialStoredWidth("missing_width", 640, 360)).toBe(640);
  });

  it("clamps saved card scale preferences", () => {
    stubLocalStorage({
      small_scale: "0.2",
      large_scale: "2"
    });

    expect(initialStoredScale("small_scale")).toBe(0.7);
    expect(initialStoredScale("large_scale")).toBe(1.5);
  });

  it("formats backend timestamps in UTC+8", () => {
    expect(formatUtc8DateTime("2026-07-04T00:05:00Z")).toBe("2026-07-04 08:05");
    expect(formatUtc8DateTime("2026-07-04T00:05:00")).toBe("2026-07-04 08:05");
  });
});
