import { describe, expect, it } from "vitest";
import { milesBetween, parseCoordinates, validateFields } from "./tripValidation";

const now = new Date(2026, 11, 14, 9, 0);
const valid = { origin: "Chicago, IL", destination: "Denver, CO", departure: "2026-12-14T10:00", load: "42000" };

describe("validateFields", () => {
  it("accepts a normal trip", () => {
    expect(validateFields(valid, now)).toEqual({});
  });

  it("asks for missing places", () => {
    const errors = validateFields({ ...valid, origin: " ", destination: "" }, now);
    expect(errors.origin).toBeDefined();
    expect(errors.destination).toBeDefined();
  });

  it("rejects the same place twice, ignoring case and spacing", () => {
    expect(validateFields({ ...valid, destination: "  chicago,   il " }, now).destination).toMatch(/at least 1 mile/);
  });

  it("limits departure to a day back and 12 days ahead", () => {
    expect(validateFields({ ...valid, departure: "2026-12-12T08:00" }, now).departure).toMatch(/past/);
    expect(validateFields({ ...valid, departure: "2026-12-13T10:00" }, now).departure).toBeUndefined();
    expect(validateFields({ ...valid, departure: "2026-12-27T10:00" }, now).departure).toMatch(/within 12 days/);
    expect(validateFields({ ...valid, departure: "" }, now).departure).toBeDefined();
  });

  it("limits load to 0-80,000 lb", () => {
    for (const load of ["", "-1", "80001", "abc"]) expect(validateFields({ ...valid, load }, now).load_weight_lb).toBeDefined();
    for (const load of ["0", "80000", "12345.5"]) expect(validateFields({ ...valid, load }, now).load_weight_lb).toBeUndefined();
  });
});

describe("parseCoordinates", () => {
  it("reads lat,lon pairs", () => {
    expect(parseCoordinates("41.88, -87.63")).toEqual({ label: "41.8800, -87.6300", lat: 41.88, lon: -87.63 });
  });

  it("ignores place names and out-of-range values", () => {
    expect(parseCoordinates("Chicago")).toBeNull();
    expect(parseCoordinates("95, 10")).toBeNull();
    expect(parseCoordinates("10, 190")).toBeNull();
  });
});

describe("milesBetween", () => {
  it("measures Chicago to Denver at roughly 920 miles", () => {
    const d = milesBetween({ label: "", lat: 41.8781, lon: -87.6298 }, { label: "", lat: 39.7392, lon: -104.9903 });
    expect(d).toBeGreaterThan(900);
    expect(d).toBeLessThan(940);
  });

  it("is zero for the same point", () => {
    expect(milesBetween({ label: "", lat: 1, lon: 2 }, { label: "", lat: 1, lon: 2 })).toBe(0);
  });
});
