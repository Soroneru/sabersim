// 表示用の小さな計算。テスト対象（util.test.ts）。


export const ROUND1_AV = 150;
export const ROUND_AV = 100;

/** 0始まりのラウンド番号。境界ちょうど（150.0）は次のラウンド。 */
export function roundIndex(av: number): number {
  if (av < ROUND1_AV - 1e-9) return 0;
  return 1 + Math.floor((av - ROUND1_AV) / ROUND_AV + 1e-9);
}

export const ELEMENT_LABEL: Record<string, string> = {
  physical: "物", fire: "炎", ice: "氷", lightning: "雷", wind: "風", quantum: "量", imaginary: "虚",
};
export const ELEMENT_NAME: Record<string, string> = {
  physical: "物理", fire: "炎", ice: "氷", lightning: "雷", wind: "風", quantum: "量子", imaginary: "虚数",
};

export const PATH_NAME: Record<string, string> = {
  destruction: "壊滅", hunt: "巡狩", erudition: "知恵", harmony: "調和", nihility: "虚無",
  preservation: "存護", abundance: "豊穣", remembrance: "記憶", elation: "愉悦",
};

export const ACTION_LABEL: Record<string, string> = {
  basic: "通常攻撃", enhanced_basic: "強化通常", skill: "戦闘スキル", ultimate: "必殺技",
  follow_up: "追加攻撃", technique: "秘技", enemy_attack: "敵の攻撃", attack: "敵の攻撃",
  memosprite_skill: "精霊スキル", countdown_expire: "カウントダウン", extra_turn: "追加ターン",
};

export type ActionKind = "basic" | "skill" | "ultimate" | "follow_up" | "enemy" | "other";

export function actionKind(action: string, isEnemy: boolean): ActionKind {
  if (isEnemy) return "enemy";
  if (action === "basic" || action === "enhanced_basic") return "basic";
  if (action === "skill" || action === "memosprite_skill") return "skill";
  if (action === "ultimate") return "ultimate";
  if (action === "follow_up") return "follow_up";
  return "other";
}

export function fmt(n: number | null | undefined, digits = 1): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "―";
  return n.toLocaleString("ja-JP", { maximumFractionDigits: digits, minimumFractionDigits: 0 });
}

export function pct(n: number | null | undefined, digits = 1): string {
  if (n === null || n === undefined) return "―";
  return `${(n * 100).toFixed(digits)}%`;
}

/** SP 増減の記号 */
export function spDeltaLabel(d: number | string): { text: string; cls: string } {
  const n = Number(d) || 0;
  if (n > 0) return { text: `+${n}`, cls: "sp-up" };
  if (n < 0) return { text: `${n}`.replace("-", "−"), cls: "sp-down" };
  return { text: "±0", cls: "sp-zero" };
}

/** Run の差分表示（例: −12.4 AV） */
export function avDiff(a: number | null, b: number | null): string {
  if (a === null || b === null) return "―";
  const d = Math.round((a - b) * 10) / 10;
  if (d === 0) return "±0";
  return `${d > 0 ? "+" : "−"}${Math.abs(d).toFixed(1)}`;
}

// ---- 最速撃破AVの推移グラフ ----

/** [累積戦闘数, その時点までの最速AV] の列。AV は単調に減る */
export type CurvePoint = [number, number];

/** 0〜max（または min〜max）を覆う、きりのよい目盛り。step は 1・2・2.5・5 ×10^n */
export function niceTicks(min: number, max: number, target = 6): number[] {
  if (!(max > min)) return [min];
  const raw = (max - min) / Math.max(1, target);
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
  const start = Math.ceil(min / step - 1e-9) * step;
  const out: number[] = [];
  for (let v = start; v <= max + step * 1e-9; v += step) out.push(Math.round(v * 1e6) / 1e6 + 0);
  return out;
}

/** battles 戦目の時点での最速AV。まだ勝てていなければ null */
export function curveValueAt(points: CurvePoint[], battles: number): number | null {
  let v: number | null = null;
  for (const [b, av] of points) {
    if (b > battles) break;
    v = av;
  }
  return v;
}

// ---- 行動前→行動後の表示 ----

/** バーの3区間（0〜1の比率）。base は前後で共通の部分、up は増えた分、down は減った分 */
export function deltaSegments(before: number, after: number, max: number): { base: number; up: number; down: number } {
  const r = (v: number) => (max > 0 ? Math.max(0, Math.min(1, v / max)) : 0);
  const b = r(before), a = r(after);
  return { base: Math.min(a, b), up: Math.max(0, a - b), down: Math.max(0, b - a) };
}

/** 「60→90」。表示の桁で同じ値なら「90」だけ */
export function fmtChange(before: number | null | undefined, after: number | null | undefined, digits = 0): string {
  const b = fmt(before, digits), a = fmt(after, digits);
  return b === a ? a : `${b}→${a}`;
}

// ---- 固有名詞の日本語名（サーバの /api/names。HoYoWiki の英語版・日本語版から自動で作る） ----

export interface DisplayNames { characters: Record<string, string>; terms: Record<string, string> }
let NAMES: DisplayNames = { characters: {}, terms: {} };

/** 起動時に一度だけ呼ぶ（main.tsx） */
export function setNames(n: DisplayNames): void {
  NAMES = { characters: n.characters ?? {}, terms: n.terms ?? {} };
}

/** "#" 以降は区別用の印。"<名前> Countdown" は「<名前>」のカウントダウン */
function term(id: string): string | null {
  const base = id.split("#")[0].trim();
  if (NAMES.terms[base]) return NAMES.terms[base];
  const m = /^(.*) Countdown$/.exec(base);
  if (m && NAMES.terms[m[1]]) return `「${NAMES.terms[m[1]]}」のカウントダウン`;
  return null;
}

/** キャラ・ユニットの日本語名。無ければ ID のまま（敵 W1E1 など） */
export function unitName(id: string): string {
  return NAMES.characters[id] ?? term(id) ?? id;
}

/** "Saber,Tribbie" のようなカンマ区切りの対象も訳す */
export function unitNames(ids: string): string {
  return ids ? ids.split(",").map((s) => unitName(s.trim())).join("、") : ids;
}

/** バフの日本語名。無ければ "#" より前の名前（光円錐・遺物はもともと日本語） */
export function buffName(id: string): string {
  return term(id) ?? id.split("#")[0].trim();
}

// ---- バフの数値効果の表示 ----

const STAT_LABEL: Record<string, string> = {
  base_hp: "基礎HP", base_atk: "基礎攻撃力", base_def: "基礎防御力", base_spd: "基礎速度",
  hp_pct: "HP", atk_pct: "攻撃力", def_pct: "防御力", spd_pct: "速度",
  hp_flat: "HP", atk_flat: "攻撃力", def_flat: "防御力", spd_flat: "速度",
  crit_rate: "会心率", crit_dmg: "会心ダメージ", break_effect: "撃破特効", break_efficiency: "弱点撃破効率",
  energy_regen: "EP回復効率", effect_hit: "効果命中", effect_res: "効果抵抗",
  healing_boost: "治癒量", healing_taken: "受ける治癒量",
  dmg_pct: "与ダメージ", def_ignore: "防御無視", res_pen: "全属性耐性貫通", dmg_reduction: "被ダメージ軽減",
  base_aggro: "基礎ヘイト値", aggro_pct: "狙われやすさ",
  dmg_wind: "風属性ダメージ", dmg_fire: "炎属性ダメージ", dmg_ice: "氷属性ダメージ",
  dmg_lightning: "雷属性ダメージ", dmg_quantum: "量子属性ダメージ", dmg_imaginary: "虚数属性ダメージ",
  dmg_physical: "物理属性ダメージ",
  dmg_basic: "通常攻撃ダメージ", dmg_skill: "戦闘スキルダメージ", dmg_ultimate: "必殺技ダメージ",
  dmg_follow_up: "追加攻撃ダメージ", dmg_additional: "付加ダメージ", dmg_dot: "持続ダメージ", dmg_break: "撃破ダメージ",
  res_pen_ultimate: "必殺技の耐性貫通",
  dmg_taken_pct: "受けるダメージ", res_all: "全属性耐性", toughness_taken_pct: "受ける削靭値",
};

/** 実数で表すフィールド（それ以外は割合） */
function isFlat(field: string): boolean {
  return field.endsWith("_flat") || field.startsWith("base_");
}

/** {"crit_dmg": 0.5} -> "会心ダメージ +50%"。層数があれば1層あたりも添える */
export function statEffectLabel(field: string, total: number, stacks = 1): string {
  const name = STAT_LABEL[field] ?? field;
  const f = (v: number) => (isFlat(field)
    ? `${v >= 0 ? "+" : "−"}${fmt(Math.abs(v), 1)}`
    : `${v >= 0 ? "+" : "−"}${fmt(Math.abs(v) * 100, 2)}%`);
  const per = stacks > 1 ? `（1層 ${f(total / stacks)} × ${stacks}層）` : "";
  return `${name} ${f(total)}${per}`;
}
