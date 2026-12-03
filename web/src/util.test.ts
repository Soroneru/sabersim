import { describe, expect, it } from "vitest";
import { actionKind, avDiff, buffName, curveValueAt, deltaSegments, fmtChange, niceTicks, roundIndex, setNames, spDeltaLabel, statEffectLabel, unitName, unitNames } from "./util";

describe("roundIndex", () => {
  it("第1ラウンドは150、以降100", () => {
    expect(roundIndex(0)).toBe(0);
    expect(roundIndex(149.99)).toBe(0);
    expect(roundIndex(150)).toBe(1);
    expect(roundIndex(249.99)).toBe(1);
    expect(roundIndex(250)).toBe(2);
  });
});

describe("表示用ヘルパ", () => {
  it("SP 増減バッジ", () => {
    expect(spDeltaLabel(1)).toEqual({ text: "+1", cls: "sp-up" });
    expect(spDeltaLabel(-1)).toEqual({ text: "−1", cls: "sp-down" });
    expect(spDeltaLabel("")).toEqual({ text: "±0", cls: "sp-zero" });
  });
  it("行動種別", () => {
    expect(actionKind("skill", false)).toBe("skill");
    expect(actionKind("basic", true)).toBe("enemy");
    expect(actionKind("enhanced_basic", false)).toBe("basic");
  });
  it("AV 差分", () => {
    expect(avDiff(85.4, 97.8)).toBe("−12.4");
    expect(avDiff(100, 100)).toBe("±0");
    expect(avDiff(null, 1)).toBe("―");
  });
});

describe("niceTicks", () => {
  it("きりのよい間隔で範囲を覆う", () => {
    expect(niceTicks(0, 3500, 7)).toEqual([0, 500, 1000, 1500, 2000, 2500, 3000, 3500]);
    expect(niceTicks(675, 800, 5)).toEqual([675, 700, 725, 750, 775, 800]);
  });
  it("幅のない範囲でも落ちない", () => {
    expect(niceTicks(5, 5)).toEqual([5]);
  });
});

describe("curveValueAt", () => {
  const pts: [number, number][] = [[3, 940], [40, 815], [80, 799]];
  it("その戦闘数までの最速を返す", () => {
    expect(curveValueAt(pts, 0)).toBeNull();
    expect(curveValueAt(pts, 3)).toBe(940);
    expect(curveValueAt(pts, 79)).toBe(815);
    expect(curveValueAt(pts, 5000)).toBe(799);
  });
});

describe("行動前→行動後", () => {
  it("増えた分と減った分を分ける", () => {
    expect(deltaSegments(60, 90, 120)).toEqual({ base: 0.5, up: 0.25, down: 0 });
    expect(deltaSegments(160, 16, 160)).toEqual({ base: 0.1, up: 0, down: 0.9 });
    expect(deltaSegments(30, 30, 0)).toEqual({ base: 0, up: 0, down: 0 });
  });
  it("表示の桁で同じなら矢印を出さない", () => {
    expect(fmtChange(60, 90)).toBe("60→90");
    expect(fmtChange(90.2, 90.4)).toBe("90");
  });
});

describe("日本語名", () => {
  it("キャラ・用語を引き、# 以降は外し、無ければIDのまま", () => {
    setNames({
      characters: { MortenaxBlade: "千冶・刃", Saber: "セイバー", Tribbie: "トリビー" },
      terms: { Numinosity: "神の啓示", "Crown of the Star": "星の冠", "Infinite Fury": "無量忿怒" },
    });
    expect(unitName("MortenaxBlade")).toBe("千冶・刃");
    expect(unitName("W1E1")).toBe("W1E1");
    expect(unitName("Infinite Fury Countdown")).toBe("「無量忿怒」のカウントダウン");
    expect(unitNames("Saber,Tribbie")).toBe("セイバー、トリビー");
    expect(buffName("Numinosity")).toBe("神の啓示");
    expect(buffName("Crown of the Star#skill")).toBe("星の冠");
    expect(buffName("知識の海に溺れる学者#crit_rate")).toBe("知識の海に溺れる学者");
    expect(buffName("海に沈んだルサカ")).toBe("海に沈んだルサカ");
  });
});

describe("バフの数値効果", () => {
  it("割合・実数・層数", () => {
    expect(statEffectLabel("crit_dmg", 0.5)).toBe("会心ダメージ +50%");
    expect(statEffectLabel("res_all", -0.2)).toBe("全属性耐性 −20%");
    expect(statEffectLabel("atk_flat", 352)).toBe("攻撃力 +352");
    expect(statEffectLabel("crit_dmg", 0.32, 8)).toBe("会心ダメージ +32%（1層 +4% × 8層）");
  });
});
