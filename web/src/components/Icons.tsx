import { useEffect, useState } from "react";
import { ELEMENT_NAME, PATH_NAME, unitName } from "../util";

/**
 * キャラの顔・属性・運命のアイコン。画像はサーバ（/api/asset/...）が初回だけ
 * StarRailRes から取得してキャッシュする。取れないときは頭文字の丸・文字バッジで代える。
 */

type Status = "loading" | "ok" | "fail";
const status = new Map<string, Status>();
const waiters = new Map<string, Set<() => void>>();

const RETRY_MS = 4000;

function load(url: string, retry = true) {
  if (retry && status.has(url)) return;
  status.set(url, "loading");
  const img = new Image();
  const done = (s: Status) => {
    status.set(url, s);
    waiters.get(url)?.forEach((f) => f());
    waiters.delete(url);
  };
  img.onload = () => done("ok");
  // 初回の取得はサーバがネットワークから取りに行くので、一時的な失敗に備えて1回だけ取り直す
  img.onerror = () => {
    if (!retry) { done("fail"); return; }
    setTimeout(() => load(`${url}`, false), RETRY_MS);
  };
  img.src = retry ? url : `${url}?retry=1`;
}

/** 画像が読めたか。同じ URL は1回だけ読み、結果を全部の表示で共有する */
export function useAsset(url: string | null): Status {
  const [, bump] = useState(0);
  useEffect(() => {
    if (!url) return;
    load(url);
    if (status.get(url) !== "loading") return;
    const f = () => bump((n) => n + 1);
    const set = waiters.get(url) ?? new Set();
    set.add(f);
    waiters.set(url, set);
    return () => { set.delete(f); };
  }, [url]);
  if (!url) return "fail";
  return status.get(url) ?? "loading";
}

export const assetUrl = (kind: "unit" | "preview" | "element" | "path" | "relic" | "lightcone", key: string) =>
  `/api/asset/${kind}/${encodeURIComponent(key)}`;

/** sabersim の識別子に揃える（取り込みデータは "Fire" / "Thunder" / "Rogue" の形で来る） */
export function normElement(e: string): string {
  const k = e.toLowerCase();
  return k === "thunder" ? "lightning" : k;
}
const RES_PATH: Record<string, string> = {
  warrior: "destruction", rogue: "hunt", mage: "erudition", shaman: "harmony", warlock: "nihility",
  knight: "preservation", priest: "abundance", memory: "remembrance",
};
export function normPath(p: string): string {
  const k = p.toLowerCase();
  return RES_PATH[k] ?? k;
}

/** 属性色（ゲームの属性カラーに合わせた、暗い背景で見やすいトーン） */
export const ELEMENT_COLOR: Record<string, string> = {
  physical: "#c9ccd1", fire: "#f2603a", ice: "#5cc8f0", lightning: "#c77cf2",
  wind: "#3fd49a", quantum: "#7d6cf2", imaginary: "#e8cf4a",
};
/** 属性が分からないときの味方の色 */
export const ALLY_COLORS = ["#f783ac", "#ffa94d", "#4dabf7", "#a9e34b"];
/** 敵は灰色（味方の属性色と被らないように） */
export const ENEMY_COLOR = "#9aa0a8";

function mix(hex: string, to: number, t: number): string {
  const n = parseInt(hex.slice(1), 16);
  const ch = [n >> 16, (n >> 8) & 255, n & 255].map((c) => Math.round(c + (to - c) * t));
  return "#" + ch.map((c) => c.toString(16).padStart(2, "0")).join("");
}

/**
 * 味方の色をパーティ順に返す。キャラの属性色を使い、同じ属性が重なったら
 * 2人目は明るく、3人目は暗くして見分けられるようにする。属性不明は既定の色。
 */
export function allyColors(elements: (string | null | undefined)[]): string[] {
  const seen = new Map<string, number>();
  return elements.map((el, i) => {
    const base = el ? ELEMENT_COLOR[normElement(el)] : undefined;
    if (!base) return ALLY_COLORS[i % ALLY_COLORS.length];
    const k = seen.get(base) ?? 0;
    seen.set(base, k + 1);
    return k === 0 ? base : k === 1 ? mix(base, 255, 0.6) : mix(base, 0, 0.35);
  });
}

const normName = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");

/** 求解結果の味方（名前の並び）の属性を、実行時のパーティ記録から引く */
export function runAllyElements(allies: string[], records: unknown[] | null | undefined): (string | null)[] {
  const recs = (records ?? []) as { tag?: string | null; element?: string | null }[];
  return allies.map((name, i) => {
    const hit = recs.find((r) => r.tag && normName(r.tag) === normName(name));
    return (hit ?? (recs.length === allies.length ? recs[i] : undefined))?.element ?? null;
  });
}

/** キャラの顔。敵（W1E1 など）は赤い菱形の印、画像が無いキャラは色付きの丸に頭文字 */
export function UnitIcon({ name, size = 22, color, enemy = false, title }: {
  name: string; size?: number; color?: string; enemy?: boolean; title?: string;
}) {
  const url = enemy ? null : assetUrl("unit", name);
  const st = useAsset(url);
  const label = unitName(name);
  const style = { width: size, height: size, borderColor: color ?? (enemy ? ENEMY_COLOR : "var(--border)") };
  if (st === "ok" && url) {
    return <img className="unit-icon" src={url} alt={label} title={title ?? label} style={style} />;
  }
  const text = enemy ? (/E(\d+)$/.exec(name)?.[1] ?? "E") : label.slice(0, 1);
  return (
    <span className={`unit-icon fallback ${enemy ? "enemy" : ""}`} title={title ?? label}
      style={{ ...style, background: enemy ? undefined : color ?? "var(--panel2)", fontSize: Math.round(size * 0.5) }}>
      {enemy ? <span className="unrotate">{text}</span> : text}
    </span>
  );
}

/** 属性アイコン。画像が無ければ色付きの1文字バッジ */
export function ElementIcon({ element, size = 18 }: { element: string; size?: number }) {
  const e = normElement(element);
  const url = assetUrl("element", e);
  const st = useAsset(url);
  const name = ELEMENT_NAME[e] ?? element;
  if (st === "ok") return <img className="el-icon" src={url} alt={name} title={name} style={{ width: size, height: size }} />;
  return <span className={`badge el el-${e}`} title={name}>{name.slice(0, 1)}</span>;
}

/** 運命アイコン。画像が無ければ文字 */
export function PathIcon({ path, size = 18 }: { path: string; size?: number }) {
  const p = normPath(path);
  const url = assetUrl("path", p);
  const st = useAsset(url);
  const name = PATH_NAME[p] ?? path;
  if (st === "ok") return <img className="path-icon" src={url} alt={name} title={name} style={{ width: size, height: size }} />;
  return <span className="muted small" title={name}>{name}</span>;
}

/** 見出しの横に置く ⓘ。説明はマウスを乗せたときだけ出す */
export function Info({ children }: { children: React.ReactNode }) {
  return (
    <span className="info" tabIndex={0} aria-label="説明"
      onClick={(e) => { e.preventDefault(); e.stopPropagation(); }}>
      ⓘ<span className="info-tip" role="tooltip">{children}</span>
    </span>
  );
}

const RELIC_PIECE: Record<string, number> = { head: 0, hands: 1, body: 2, feet: 3, sphere: 0, rope: 1 };

/** 遺物のアイコン（セットと部位で決まる）。画像が無ければ部位の1文字 */
export function RelicIcon({ setId, slot, size = 32, title }: {
  setId: number; slot: string; size?: number; title?: string;
}) {
  const url = assetUrl("relic", `${setId}_${RELIC_PIECE[slot] ?? 0}`);
  const st = useAsset(url);
  if (st === "ok") return <img className="relic-icon" src={url} alt="" title={title} style={{ width: size, height: size }} />;
  return <span className="relic-icon fallback" title={title} style={{ width: size, height: size }} />;
}

/** セットのアイコン（セット効果のチップ用） */
export function RelicSetIcon({ setId, size = 16 }: { setId: number; size?: number }) {
  const url = assetUrl("relic", String(setId));
  const st = useAsset(url);
  if (st !== "ok") return null;
  return <img className="relic-set-icon" src={url} alt="" style={{ width: size, height: size }} />;
}

/** 光円錐のアイコン */
export function LightConeIcon({ tid, size = 44, title }: { tid: number; size?: number; title?: string }) {
  const url = assetUrl("lightcone", String(tid));
  const st = useAsset(url);
  const h = Math.round(size * 1.17);
  if (st === "ok") return <img className="lc-icon" src={url} alt="" title={title} style={{ width: size, height: h }} />;
  return <span className="lc-icon fallback" title={title} style={{ width: size, height: h }} />;
}
