import { describe, expect, it } from "vitest";
import { ALLY_COLORS, ELEMENT_COLOR, allyColors, assetUrl, normElement, normPath, runAllyElements } from "./components/Icons";

describe("アイコンの識別子", () => {
  it("取り込みデータの属性名・運命名を sabersim の識別子に揃える", () => {
    expect(normElement("Thunder")).toBe("lightning");
    expect(normElement("Fire")).toBe("fire");
    expect(normElement("quantum")).toBe("quantum");
    expect(normPath("Rogue")).toBe("hunt");
    expect(normPath("Memory")).toBe("remembrance");
    expect(normPath("harmony")).toBe("harmony");
  });
  it("URL はキーをエスケープする", () => {
    expect(assetUrl("unit", "Saber")).toBe("/api/asset/unit/Saber");
    expect(assetUrl("unit", "a/b")).toBe("/api/asset/unit/a%2Fb");
  });
  it("味方の色は属性色。同じ属性の2人目は明るくして見分ける", () => {
    const c = allyColors(["Wind", "quantum", "Fire", "wind"]);
    expect(c.slice(0, 3)).toEqual([ELEMENT_COLOR.wind, ELEMENT_COLOR.quantum, ELEMENT_COLOR.fire]);
    expect(c[3]).not.toBe(ELEMENT_COLOR.wind);
    expect(new Set(c).size).toBe(4);
    expect(allyColors(["Thunder"])[0]).toBe(ELEMENT_COLOR.lightning);
    expect(allyColors([null, "???"])).toEqual([ALLY_COLORS[0], ALLY_COLORS[1]]);
  });
  it("求解結果の味方名をパーティ記録のタグで属性に引き当てる（並び順が違っても）", () => {
    const recs = [{ tag: "saber", element: "Wind" }, { tag: "mortenaxblade", element: "Fire" }, { tag: "tribbie", element: "Quantum" }];
    expect(runAllyElements(["Saber", "Tribbie", "MortenaxBlade"], recs)).toEqual(["Wind", "Quantum", "Fire"]);
    expect(runAllyElements(["Saber"], null)).toEqual([null]);
  });
});
