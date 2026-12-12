import { describe, expect, it } from "vitest";
import { addHours, defaultDeparture, formatDuration, localInputToIso } from "./format";
import { riskColor, scoreToRgb } from "./riskColors";

describe("format helpers", () => {
  it("formats durations", () => {
    expect(formatDuration(45)).toBe("45m");
    expect(formatDuration(125)).toBe("2h 05m");
  });

  it("rounds default departure up to the next quarter hour", () => {
    expect(defaultDeparture(new Date(2026, 11, 14, 9, 1))).toBe("2026-12-14T09:15");
    expect(defaultDeparture(new Date(2026, 11, 14, 9, 45))).toBe("2026-12-14T09:45");
  });

  it("converts local input values to ISO instants", () => {
    expect(localInputToIso("2026-12-14T09:15")).toBe(new Date(2026, 11, 14, 9, 15).toISOString());
  });

  it("adds hours", () => {
    expect(addHours("2026-12-14T00:00:00.000Z", 5)).toBe("2026-12-14T05:00:00.000Z");
  });
});

describe("risk colours", () => {
  it("maps levels to distinct colours", () => {
    expect(new Set([0, 1, 2, 3, 4].map(riskColor)).size).toBe(5);
  });

  it("interpolates scores between level colours", () => {
    expect(scoreToRgb(0)).toEqual([46, 158, 91]);
    expect(scoreToRgb(4)).toEqual([106, 27, 154]);
    const mid = scoreToRgb(0.5);
    expect(mid[0]).toBeGreaterThan(46);
    expect(mid[0]).toBeLessThan(230);
  });
});
