// 装備（遺物・光円錐）の表示用ヘルパー
import type { Loadout, PartyDef, RelicSlot } from "./types";

export const SLOTS: RelicSlot[] = ["head", "hands", "body", "feet", "sphere", "rope"];
export const SLOT_LABEL: Record<RelicSlot, string> = {
  head: "頭", hands: "手", body: "胴", feet: "脚", sphere: "次元球", rope: "連結縄",
};

/** 内部プロパティ名 -> 表示名 */
export const STAT_LABEL: Record<string, string> = {
  HPDelta: "HP", HPAddedRatio: "HP%", AttackDelta: "攻撃力", AttackAddedRatio: "攻撃力%",
  DefenceDelta: "防御力", DefenceAddedRatio: "防御力%", SpeedDelta: "速度",
  CriticalChanceBase: "会心率", CriticalDamageBase: "会心ダメ", StatusProbabilityBase: "効果命中",
  StatusResistanceBase: "効果抵抗", BreakDamageAddedRatioBase: "撃破特効", SPRatioBase: "EP回復効率",
  HealRatioBase: "治癒量", PhysicalAddedRatio: "物理与ダメ", FireAddedRatio: "炎与ダメ",
  IceAddedRatio: "氷与ダメ", ThunderAddedRatio: "雷与ダメ", WindAddedRatio: "風与ダメ",
  QuantumAddedRatio: "量子与ダメ", ImaginaryAddedRatio: "虚数与ダメ",
};

/** 実数で表すプロパティ（それ以外は割合） */
export function isFlat(prop: string): boolean {
  return prop.endsWith("Delta");
}

export function statLabel(prop: string): string {
  return STAT_LABEL[prop] ?? prop;
}

export function fmtStat(prop: string, value: number): string {
  if (isFlat(prop)) return prop === "SpeedDelta" ? value.toFixed(1) : String(Math.round(value));
  return `${(value * 100).toFixed(1)}%`;
}

/** 入力欄の値（割合は % の数）とサーバに送る値の変換 */
export function toInput(prop: string, value: number): number {
  return isFlat(prop) ? value : +(value * 100).toFixed(4);
}
export function fromInput(prop: string, input: number): number {
  return isFlat(prop) ? input : input / 100;
}

/** オーナメント（次元球・連結縄）のセットか。ID 300 番台 */
export function isOrnamentSet(setId: number): boolean {
  return setId >= 300;
}
export function slotAccepts(slot: RelicSlot, setId: number): boolean {
  return (slot === "sphere" || slot === "rope") === isOrnamentSet(setId);
}

/** 1キャラの付け替えを更新する。空になったら消す */
export function updateLoadout(p: PartyDef, avatarId: number, f: (lo: Loadout) => void): void {
  const key = String(avatarId);
  const all = { ...(p.loadouts ?? {}) };
  const lo: Loadout = { light_cone: all[key]?.light_cone ?? null, relics: { ...(all[key]?.relics ?? {}) } };
  f(lo);
  if (!lo.light_cone && !Object.keys(lo.relics ?? {}).length) delete all[key];
  else all[key] = lo;
  p.loadouts = all;
}

export function isLoadoutEmpty(lo: Loadout | undefined): boolean {
  return !lo || (!lo.light_cone && !Object.keys(lo.relics ?? {}).length);
}
