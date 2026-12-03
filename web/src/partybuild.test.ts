import { describe, expect, it } from "vitest";
import { lcBadge } from "./components/PartyBuild";

describe("lcBadge", () => {
  const lc = (level: number, superimpose: number) =>
    ({ tid: 1, name: null, level, superimpose, base_stats: {}, implemented: true });
  it("Lv80・重畳1 のときは出さない", () => expect(lcBadge(lc(80, 1))).toBe(""));
  it("違うときだけ出す", () => {
    expect(lcBadge(lc(30, 5))).toBe("Lv30・重畳5");
    expect(lcBadge(lc(80, 5))).toBe("重畳5");
    expect(lcBadge(null)).toBe("");
  });
});
