import { describe, expect, it } from "vitest";
import { fmtStat, fromInput, isLoadoutEmpty, slotAccepts, toInput, updateLoadout } from "./equip";
import type { PartyDef } from "./types";

const party = (): PartyDef => ({ id: "p", name: "p", source: "profile", enka_file: null, order: [], deltas: {} });

describe("equip", () => {
  it("formats flat and ratio stats", () => {
    expect(fmtStat("SpeedDelta", 7.2)).toBe("7.2");
    expect(fmtStat("HPDelta", 705.6)).toBe("706");
    expect(fmtStat("CriticalDamageBase", 0.11664)).toBe("11.7%");
  });
  it("converts input values", () => {
    expect(toInput("CriticalChanceBase", 0.0324)).toBe(3.24);
    expect(fromInput("CriticalChanceBase", 3.24)).toBeCloseTo(0.0324);
    expect(fromInput("SpeedDelta", 2.6)).toBe(2.6);
  });
  it("checks slot and set kind", () => {
    expect(slotAccepts("head", 110)).toBe(true);
    expect(slotAccepts("sphere", 110)).toBe(false);
    expect(slotAccepts("rope", 328)).toBe(true);
  });
  it("updates and clears loadouts", () => {
    const p = party();
    updateLoadout(p, 1014, (lo) => { lo.relics!.feet = "r-1"; });
    expect(p.loadouts?.["1014"]?.relics).toEqual({ feet: "r-1" });
    updateLoadout(p, 1014, (lo) => { lo.light_cone = { tid: 23045, level: 80, superimpose: 1 }; });
    expect(p.loadouts?.["1014"]?.light_cone?.tid).toBe(23045);
    updateLoadout(p, 1014, (lo) => { lo.relics = {}; lo.light_cone = null; });
    expect(p.loadouts?.["1014"]).toBeUndefined();
    expect(isLoadoutEmpty(undefined)).toBe(true);
  });
});
