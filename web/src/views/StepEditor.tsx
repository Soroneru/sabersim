import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { useStore } from "../store";
import { SpBadge } from "../components/Badges";
import { ENEMY_COLOR, Info, UnitIcon } from "../components/Icons";
import type { Route, TimelineEntry } from "../types";
import { ACTION_LABEL, fmt, unitName } from "../util";
import { TurnHead, TurnSequence } from "./RunView";

/* ---------------- データの形（/api/runs/{id}/steps, /whatif） ---------------- */

export interface StepTag {
  dec: number; src: string | null; kind: "action" | "ultimate_order"; actor: string;
  options: (string | null)[]; chosen: string | null; av: number;
  /** pre_action_ultimate（主行動の前）/ reaction（後）など。古い応答には無い */
  phase?: string;
  /** 判断の身元（誰の何回目のターンの、どの判断か）。変更リストで使う */
  ident?: unknown;
}

const isPre = (h: StepTag) => h.phase === "pre_action_ultimate" || h.phase === "start";

/** 必殺を見送った判断。押せる場合は選択肢を開く */
function HoldLines({ hs, open, setOpen, onChoose, prefix }: {
  hs: StepTag[]; open: string | null; setOpen?: (k: string | null) => void;
  onChoose?: (t: StepTag, c: string | null) => void; prefix: string;
}) {
  return <>{hs.map((h) => {
    const k = `${prefix}h${h.dec}`;
    const label = `必殺見送り（${h.options.filter(Boolean).map((x) => unitName(String(x))).join("・")}）`;
    return (
      <div key={h.dec}>
        <div className="turn-line">
          {setOpen
            ? <button className={`dp hold ${open === k ? "on" : ""}`} onClick={() => setOpen(open === k ? null : k)}>{label} ▾</button>
            : <span className="hold-chip">{label}</span>}
        </div>
        {setOpen && onChoose && open === k && <OptionPicker tag={h} onChoose={onChoose} />}
      </div>
    );
  })}</>;
}
export interface StepsInfo { tags: Record<string, StepTag>; holds: Record<string, StepTag[]> }
interface AlignRow { o: number | null; t: number | null; kind: "same" | "moved" | "replaced" | "only_o" | "only_t"; dav: number | null }
export interface ChainCol {
  route: Route; tags: Record<string, StepTag>; holds: Record<string, StepTag[]>;
  blocked: Record<string, { kind: string; actor: string; wanted: string | null; reason: string }[]>;
  unapplied: unknown[]; edits: number; align: AlignRow[] | null;
  change: null | { kind: string; actor: string; from: string | null; to: string | null; av: number | null;
    dec: number | null; applied: boolean; reverted: boolean };
}
export interface ChainResult { cols: ChainCol[] }
export interface WhatIfResult {
  index: number; kind: string; actor: string; from: string | null; to: string | null; av: number;
  route: Route; align: AlignRow[];
  otags: Record<string, StepTag>; oholds: Record<string, StepTag[]>;
  ttags: Record<string, StepTag>; tholds: Record<string, StepTag[]>;
  blocked: Record<string, { kind: string; actor: string; wanted: string | null; reason: string }[]>;
  lost: { kind: string; actor: string; reason: string }[];
  late: number; newk: number; script: unknown[];
}

/** 遅い側を対応する行より下げる量（px） */
const SHIFT = 18;

const SRC_LABEL: Record<string, string> = { new: "元に予定なし→既定", fallback: "選べず既定" };

const choiceLabel = (kind: string, c: string | null) =>
  kind === "action" ? (ACTION_LABEL[c ?? ""] ?? String(c)) : c === null ? "誰も撃たない" : unitName(c);
const M = (v: number) => (Math.abs(v) >= 1e5 ? `${(v / 1e6).toFixed(2)}M` : `${(v / 1e3).toFixed(1)}k`);
const sg = (v: number) => (v > 0 ? "+" : "−");

/* ---------------- 結果タブの「行動シーケンス」カード ---------------- */

export function StepCard({ runId, routeIndex, route, colors }: {
  runId: string; routeIndex: number; route: Route; colors: string[];
}) {
  const [edit, setEdit] = useState(false);
  const [steps, setSteps] = useState<StepsInfo | null>(null);
  // 変更リスト（変更した順）。列 k は先頭 k 個の変更をかけた結果
  const [edits, setEdits] = useState<[unknown, string | null][]>([]);
  const [cols, setCols] = useState<ChainCol[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [onlyDiff, setOnlyDiff] = useState(false);

  useEffect(() => { setSteps(null); setEdits([]); setCols(null); setEdit(false); }, [runId, routeIndex]);
  useEffect(() => {
    if (!edit || steps) return;
    api.steps(runId, routeIndex).then(setSteps).catch((e) => setErr(String(e.message ?? e)));
  }, [edit, steps, runId, routeIndex]);

  const enemies = useMemo(() => new Set(route.units.enemies.flat()), [route]);
  const color = (name: string) => {
    const i = route.units.allies.indexOf(name);
    return i >= 0 ? colors[i] : enemies.has(name) ? ENEMY_COLOR : "#8a8f98";
  };

  const run = (next: [unknown, string | null][]) => {
    if (!next.length) { setEdits([]); setCols(null); return; }
    setBusy(true); setErr(null);
    api.chain(runId, { route: routeIndex, edits: next })
      .then((r) => { setEdits(next); setCols(r.cols); })
      .catch((e) => setErr(String(e.message ?? e)))
      .finally(() => setBusy(false));
  };
  const [saving, setSaving] = useState(false);
  const save = () => {
    setSaving(true); setErr(null);
    api.saveChain(runId, { route: routeIndex, edits })
      .then(async (r) => {
        const st = useStore.getState();
        await st.refreshRuns();
        st.log("INFO", `${r.run_id} として保存しました（${runId} ＋${r.edits}手、${r.outcome === "victory" ? `${fmt(r.clear_av)} AV` : r.outcome}）`);
        st.select({ kind: "run", id: r.run_id });
      })
      .catch((e) => setErr(String(e.message ?? e)))
      .finally(() => setSaving(false));
  };
  /** 列 col の判断を変える。右に列があればそこから分かれ直す */
  const choose = (col: number, tag: StepTag, choice: string | null) => {
    const right = (cols?.length ?? 1) - 1 - col;
    if (right > 0 && !window.confirm(`この列より右の変更 ${right} 件を消して、ここから分かれ直します。よろしいですか？`)) return;
    run([...edits.slice(0, col), [tag.ident, choice]]);
  };

  return (
    <section className="card">
      <div className="card-head">
        <h3>行動シーケンス</h3>
        {edit && <Info>▾ の付いた行が決定点です。押すと選べる手が出ます。手を変えると右に列が増え、さらにその列で次の一手を変えられます。
          変えていない判断はいつも元の手順から引き継ぐので、元の手に戻せば元どおりになります。</Info>}
        <span className="spacer" />
        {busy && <span className="pill"><span className="spinner small" /> 再生中…</span>}
        {cols && <label className="small"><input type="checkbox" checked={onlyDiff} onChange={(e) => setOnlyDiff(e.target.checked)} /> 変化のある行だけ</label>}
        <button className={edit ? "primary" : ""} onClick={() => { setEdit(!edit); setEdits([]); setCols(null); }}>
          {edit ? "✎ 編集をやめる" : "✎ 手順を編集"}</button>
      </div>
      {err && <div className="error-box">{err}</div>}
      {!edit && <TurnSequence route={route} colors={colors} />}
      {edit && !cols && (steps
        ? <EditSequence route={route} tags={steps.tags} holds={steps.holds} color={color} enemies={enemies}
            onChoose={(t, c) => choose(0, t, c)} />
        : <div className="empty">決定点を読み込み中…</div>)}
      {edit && cols && cols.length > 1 && (
        <>
          <ChainStrip cols={cols} onUndo={() => run(edits.slice(0, -1))} onReset={() => run([])} onSave={save} saving={saving} />
          <OverlayChart orig={cols[cols.length - 2].route} trial={cols[cols.length - 1].route}
            av={cols[cols.length - 1].change?.av ?? 0} colors={colors} />
          <ChainView cols={cols} color={color} enemies={enemies} onlyDiff={onlyDiff} onChoose={choose} />
        </>
      )}
    </section>
  );
}

/* ---------------- 決定点つきのシーケンス（変更前） ---------------- */

interface Turn { tid: string; owner: string; av: number; rows: number[]; key: string }

function turnsOf(tl: TimelineEntry[], from = -1): Turn[] {
  const g: Turn[] = [];
  tl.forEach((e, i) => {
    if (!e.actor || e.depth !== 0 || e.av < from - 1e-6) return;
    const tid = String(e.turn_id ?? `${e.turn_owner}@${e.av}`);
    let t = g[g.length - 1];
    if (!t || t.tid !== tid) { t = { tid, owner: e.turn_owner || e.actor, av: e.av, rows: [], key: "" }; g.push(t); }
    t.rows.push(i);
  });
  const seen: Record<string, number> = {};
  for (const t of g) { const k = `${fmt(t.av)}|${t.owner}`; seen[k] = (seen[k] ?? 0) + 1; t.key = `${k}|${seen[k]}`; }
  return g;
}

function OptionPicker({ tag, onChoose }: { tag: StepTag; onChoose: (t: StepTag, c: string | null) => void }) {
  return (
    <div className="step-opts">
      <span className="muted small">#{tag.dec} {tag.kind === "action" ? `${unitName(tag.actor)}の行動` : "必殺技の順番"}：</span>
      {tag.options.map((o) => (
        <button key={String(o)} className={`small ${o === tag.chosen ? "primary" : ""}`} disabled={o === tag.chosen}
          onClick={() => onChoose(tag, o)}>{choiceLabel(tag.kind, o)}</button>
      ))}
    </div>
  );
}

function EditSequence({ route, tags, holds, color, enemies, onChoose }: {
  route: Route; tags: Record<string, StepTag>; holds: Record<string, StepTag[]>;
  color: (n: string) => string; enemies: Set<string>; onChoose: (t: StepTag, c: string | null) => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const tl = route.timeline;
  return (
    <div className="turn-seq">
      {turnsOf(tl).map((t) => (
        <div key={t.tid} className={`turn ${enemies.has(t.owner) ? "enemy" : ""}`}>
          <TurnHead owner={t.owner} av={t.av} color={color(t.owner)} enemy={enemies.has(t.owner)} />
          <div className="turn-lines">
            {!t.rows.some((i) => tl[i].turn_phase === "main_action" && tl[i].actor === t.owner) &&
              <HoldLines hs={(holds[t.tid] ?? []).filter(isPre)} open={open} setOpen={setOpen} onChoose={onChoose} prefix="" />}
            {t.rows.map((i) => {
              const e = tl[i]; const tag = tags[String(i)];
              const main = e.turn_phase === "main_action" && e.actor === t.owner;
              return (
                <div key={i}>
                  {main && <HoldLines hs={(holds[t.tid] ?? []).filter(isPre)} open={open} setOpen={setOpen} onChoose={onChoose} prefix="" />}
                  <div className={`turn-line ${main ? "main" : ""}`} style={{ ["--c" as string]: color(e.actor) }}>
                    <UnitIcon name={e.actor} size={18} color={color(e.actor)} enemy={enemies.has(e.actor)} />
                    {e.actor !== t.owner && <span>{unitName(e.actor)}</span>}
                    {tag
                      ? <button className={`dp ${open === `r${i}` ? "on" : ""}`} onClick={() => setOpen(open === `r${i}` ? null : `r${i}`)}>
                        {e.action_label || (ACTION_LABEL[e.action] ?? e.action)} ▾</button>
                      : <span className="turn-act">{e.action_label || (ACTION_LABEL[e.action] ?? e.action)}</span>}
                    {!enemies.has(e.actor) && Number(e.sp_delta) !== 0 && <SpBadge delta={e.sp_delta} />}
                    <span className="seq-dmg">{e.damage ? M(e.damage) : ""}</span>
                  </div>
                  {tag && open === `r${i}` && <OptionPicker tag={tag} onChoose={onChoose} />}
                </div>
              );
            })}
            <HoldLines hs={(holds[t.tid] ?? []).filter((h) => !isPre(h))} open={open} setOpen={setOpen} onChoose={onChoose} prefix="" />
          </div>
        </div>
      ))}
    </div>
  );
}

/* ---------------- 状態の重ね描き ---------------- */

function OverlayChart({ orig, trial, av, colors }: { orig: Route; trial: Route; av: number; colors: string[] }) {
  const ref = useRef<HTMLDivElement>(null);
  const [W, setW] = useState(800);
  const [open, setOpen] = useState(true);
  useLayoutEffect(() => {
    const el = ref.current; if (!el) return;
    const ro = new ResizeObserver(() => setW(el.clientWidth - 2)); ro.observe(el); setW(el.clientWidth - 2);
    return () => ro.disconnect();
  }, [open]);
  const allies = orig.units.allies;
  type Pt = { av: number; s: TimelineEntry };
  const series: { label: string; col: string; fn: (e: TimelineEntry) => number }[] = [
    { label: "SP", col: "#c8ccd2", fn: (e) => (Number(e.sp_after) || 0) / 5 },
    ...allies.map((a, i) => ({
      label: `${unitName(a)} EP`, col: colors[i],
      fn: (e: TimelineEntry) => { const u = (e.after ?? e.before).allies.find((x) => x.name === a); return u && u.max_energy ? (u.energy ?? 0) / u.max_energy : 0; },
    })),
    { label: "敵HP", col: "#e05a5a", fn: (e) => { const es = (e.after ?? e.before).enemies; const m = es.reduce((s, u) => s + u.max_hp, 0); return m ? es.reduce((s, u) => s + Math.max(0, u.hp), 0) / m : 0; } },
  ];
  const T0 = Math.floor((av - 15) / 10) * 10, T1 = Math.ceil((trial.clear_av + 5) / 10) * 10;
  const L = 90, R = 10, top = 6, bh = 44, H = top + bh * series.length + 20;
  const X = (t: number) => L + ((t - T0) / (T1 - T0)) * (W - L - R);
  const Y = (i: number, v: number) => top + bh * i + bh - 4 - Math.max(0, Math.min(1, v)) * (bh - 10);
  const path = (tl: TimelineEntry[], i: number, fn: (e: TimelineEntry) => number) => {
    const acts: Pt[] = tl.filter((e) => e.actor).map((e) => ({ av: e.av, s: e }));
    const pre = acts.filter((p) => p.av < T0);
    const pts: [number, number][] = pre.length ? [[T0, fn(pre[pre.length - 1].s)]] : [];
    for (const p of acts) if (p.av >= T0) pts.push([Math.min(T1, p.av), fn(p.s)]);
    return pts.map(([t, v], k) => (k ? `H${X(t).toFixed(1)}V${Y(i, v).toFixed(1)}` : `M${X(t).toFixed(1)},${Y(i, v).toFixed(1)}`)).join("");
  };
  const step = T1 - T0 > 120 ? 20 : 10;
  return (
    <div className="step-chart" ref={ref}>
      <div className="step-chart-head">
        <button className="icon-btn" onClick={() => setOpen(!open)} title="折りたたみ">{open ? "▾" : "▸"}</button>
        <b>状態の重ね描き</b><span className="muted small">点線＝ひとつ前の列、実線＝最新の列。縦の点線は変更した時刻</span>
      </div>
      {open && <svg width={W} height={H} className="timeline">
        {series.map((s, i) => (
          <g key={s.label}>
            <line x1={L} x2={W - R} y1={top + bh * (i + 1) - 4} y2={top + bh * (i + 1) - 4} className="grid" />
            <text x={4} y={top + bh * i + bh / 2 + 4} className="lane-label ally">{s.label}</text>
            <path d={path(orig.timeline, i, s.fn)} fill="none" stroke="#a0a4ab" strokeWidth={1.3} strokeDasharray="4 3" />
            <path d={path(trial.timeline, i, s.fn)} fill="none" stroke={s.col} strokeWidth={1.8} />
          </g>
        ))}
        {Array.from({ length: Math.floor((T1 - T0) / step) + 1 }, (_, k) => T0 + k * step).map((t) => (
          <text key={t} x={X(t) - 8} y={H - 5} className="tick">{t}</text>
        ))}
        <line x1={X(av)} x2={X(av)} y1={top} y2={H - 20} stroke="#5b8def" strokeDasharray="3 3" />
      </svg>}
    </div>
  );
}

/* ---------------- 変更の帯 ---------------- */

const changeText = (c: NonNullable<ChainCol["change"]>) =>
  c.kind === "action"
    ? `${unitName(c.actor)}の行動：${choiceLabel("action", c.from)} → ${choiceLabel("action", c.to)}`
    : `必殺の順番：${choiceLabel("ult", c.from)} → ${choiceLabel("ult", c.to)}`;
const dAv = (a: number, b: number) => `${a - b >= 0 ? "+" : "−"}${fmt(Math.abs(a - b))}`;

function ChainStrip({ cols, onUndo, onReset, onSave, saving }: {
  cols: ChainCol[]; onUndo: () => void; onReset: () => void; onSave: () => void; saving: boolean;
}) {
  const base = cols[0].route.clear_av;
  const go = (k: number) => document.getElementById(`chain-col-${Math.max(0, k - 1)}`)?.scrollIntoView({ behavior: "smooth", inline: "start", block: "nearest" });
  return (
    <div className="chain-strip">
      {cols.map((c, k) => (
        <span key={k} className="chain-step-wrap">
          {k > 0 && <span className="chain-arrow">›</span>}
          <button className={`chain-step ${k === cols.length - 1 ? "on" : ""}`} onClick={() => go(k)}
            title={c.change ? changeText(c.change) : "元の手順"}>
            <span>{k ? (c.change?.reverted ? "戻す" : `#${c.change?.dec ?? "?"}`) : "元"}</span>
            <b>{fmt(c.route.clear_av)}</b>
            {k > 0 && <span className="muted small">{dAv(c.route.clear_av, base)}</span>}
          </button>
        </span>
      ))}
      <span className="spacer" />
      <button onClick={onUndo}>最後の変更を取り消す</button>
      <button onClick={onReset}>すべて元に戻す</button>
      <button onClick={onSave} disabled={saving || !cols[cols.length - 1].edits}
        title="右端の列の手順を新しい Run として保存（元の Run はそのまま）">{saving ? "保存中…" : "別の Run として保存"}</button>
      <button className="primary" disabled title="ここまでの変更を固定してソルバーで続きを探索（次の段階で実装）">▶ ここまで固定して続きを探索</button>
    </div>
  );
}

/* ---------------- 列を右に連ねたシーケンス ---------------- */

function ChainView({ cols, color, enemies, onlyDiff, onChoose }: {
  cols: ChainCol[]; color: (n: string) => string; enemies: Set<string>; onlyDiff: boolean;
  onChoose: (col: number, t: StepTag, c: string | null) => void;
}) {
  const view = useRef<HTMLDivElement>(null);
  const track = useRef<HTMLDivElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [cw, setCw] = useState(480);
  const GUT = 56;
  // 列 k と k-1 の対応（L: 左の行 -> 行、R: 右の行 -> 行）
  const pairs = cols.map((c) => {
    const L = new Map<number, AlignRow>(), R = new Map<number, AlignRow>();
    for (const r of c.align ?? []) if (r.o !== null && r.t !== null) { L.set(r.o, r); R.set(r.t, r); }
    return { L, R };
  });
  const changedRow = (k: number, i: number) => {
    if (!k) return false;
    const r = pairs[k].R.get(i), tl = cols[k].route.timeline, pv = cols[k - 1].route.timeline;
    return !r || r.kind !== "same" || !!r.dav || Math.abs((tl[i].damage || 0) - (pv[r.o!].damage || 0)) >= 1;
  };
  const changedNext = (k: number, i: number) => {
    if (k + 1 >= cols.length) return false;
    const r = pairs[k + 1].L.get(i);
    return !r || changedRow(k + 1, r.t!);
  };

  // 全列で変わっていない先頭のターン数
  const turnLists = cols.map((c) => turnsOf(c.route.timeline));
  let common = Math.min(...turnLists.map((t) => t.length));
  for (let k = 1; k < cols.length; k++) {
    const A = turnLists[k - 1], B = turnLists[k];
    let j = 0;
    while (j < common && A[j].key === B[j].key && A[j].rows.length === B[j].rows.length
      && B[j].rows.every((i) => !changedRow(k, i)) && A[j].rows.every((i) => pairs[k].L.has(i))) j++;
    common = Math.min(common, j);
  }
  const [fold, setFold] = useState(true);
  // 畳む／開くの後も、押した帯が画面に残るようにする
  const toggleFold = (v: boolean) => {
    setFold(v);
    requestAnimationFrame(() => track.current?.querySelector<HTMLElement>(".chain-fold")?.scrollIntoView({ block: "nearest" }));
  };
  const commonAv = common ? turnLists[0][common - 1].av : 0;

  const column = (c: ChainCol, k: number) => {
    const tl = c.route.timeline, prev = k ? cols[k - 1].route.timeline : null;
    const base = cols[0].route.clear_av, pclear = k ? cols[k - 1].route.clear_av : base;
    return (
      <div className="chain-col" id={`chain-col-${k}`} key={k} style={{ width: cw }}>
        <div className="chain-hd">
          <div className="chain-hd-t"><b>{k ? `変更${k}` : "元"}</b><span className="chain-av">{fmt(c.route.clear_av)}</span><span className="muted">AV</span>
            {k > 0 && <><span className="tg-av">前から {dAv(c.route.clear_av, pclear)}</span><span className="tg-av">元から {dAv(c.route.clear_av, base)}</span></>}</div>
          <div className="muted small">{c.change ? `#${c.change.dec ?? "?"}（${fmt(c.change.av ?? 0)} AV）${changeText(c.change)}${c.change.reverted ? "（元の手に戻したので変更を外した）" : ""}` : "保存されている手順"}</div>
          {c.unapplied.length > 0 && <div className="warnl small">⚠ 前の変更で生まれた判断への変更 {c.unapplied.length} 件は、その判断が無くなったので外れました</div>}
        </div>
        {common > 0 && fold && (
          <div className="turn chain-fold" data-k="__common" data-common-end="1" onClick={() => toggleFold(false)}>
            ▸ 全列で同じ部分 {common} ターン（〜{fmt(commonAv)} AV）を表示
          </div>
        )}
        {common > 0 && !fold && (
          <div className="turn chain-fold open" data-k="__common_h" onClick={() => toggleFold(true)}>▾ 全列で同じ部分 {common} ターン（〜{fmt(commonAv)} AV）を畳む</div>
        )}
        {turnLists[k].map((t, ti) => {
          if (fold && ti < common) return null;
          const rows = t.rows.filter((i) => !onlyDiff || changedRow(k, i) || changedNext(k, i));
          const bl = c.blocked[t.tid] ?? [];
          if (onlyDiff && !rows.length && !bl.length) return null;
          const hs = c.holds[t.tid] ?? [];
          const hasMain = t.rows.some((i) => tl[i].turn_phase === "main_action" && tl[i].actor === t.owner);
          const hold = (pre: boolean) => <HoldLines hs={hs.filter((h) => isPre(h) === pre)} open={open} setOpen={setOpen}
            onChoose={(tg, ch) => onChoose(k, tg, ch)} prefix={`${k}-`} />;
          return (
            <div key={t.tid} className={`turn ${enemies.has(t.owner) ? "enemy" : ""}`} data-k={t.key}
              data-common-end={!fold && ti === common - 1 ? "1" : undefined}>
              <TurnHead owner={t.owner} av={t.av} color={color(t.owner)} enemy={enemies.has(t.owner)} />
              <div className="turn-lines">
                {!hasMain && hold(true)}
                {rows.map((i) => {
                  const e = tl[i]; const tag = c.tags[String(i)];
                  const r = k ? pairs[k].R.get(i) : undefined;
                  const main = e.turn_phase === "main_action" && e.actor === t.owner;
                  const dd = r && prev ? (e.damage || 0) - (prev[r.o!].damage || 0) : 0;
                  const id = `${k}-${i}`;
                  const isNew = !!tag && k > 0 && c.change?.dec === tag.dec;
                  return (
                    <div key={i}>
                      {main && hold(true)}
                      <div className={`turn-line ${main ? "main" : ""} ${k && !r ? "unm" : ""}`} data-row={id}
                        style={{ ["--c" as string]: color(e.actor) }}>
                        <UnitIcon name={e.actor} size={18} color={color(e.actor)} enemy={enemies.has(e.actor)} />
                        {e.actor !== t.owner && <span>{unitName(e.actor)}</span>}
                        {tag
                          ? <button className={`dp ${isNew ? "changed" : tag.src === "changed" ? "edited" : ""} ${open === id ? "on" : ""}`}
                              onClick={() => setOpen(open === id ? null : id)}>{e.action_label || (ACTION_LABEL[e.action] ?? e.action)} ▾</button>
                          : <span className="turn-act">{e.action_label || (ACTION_LABEL[e.action] ?? e.action)}</span>}
                        {!enemies.has(e.actor) && Number(e.sp_delta) !== 0 && <SpBadge delta={e.sp_delta} />}
                        {r && Math.abs(r.dav ?? 0) >= 0.05 && <span className="tg-av">AV {sg(r.dav!)}{fmt(Math.abs(r.dav!))}</span>}
                        {tag?.src && SRC_LABEL[tag.src] && <span className="src-tag">{SRC_LABEL[tag.src]}</span>}
                        {k > 0 && !r && <span className="src-tag">前の列に無い</span>}
                        <span className="seq-dmg">{e.damage ? M(e.damage) : Math.abs(dd) >= 1 ? "0" : ""}
                          {Math.abs(dd) >= 1 && <span className="dd">{sg(dd)}{M(Math.abs(dd))}</span>}</span>
                      </div>
                      {tag && open === id && <OptionPicker tag={tag} onChoose={(tg, ch) => onChoose(k, tg, ch)} />}
                    </div>
                  );
                })}
                {bl.map((x, j) => (
                  <div key={`b${j}`} className="turn-line warnl">⚠ {unitName(x.actor)}の{x.kind === "action" ? `${ACTION_LABEL[x.wanted ?? ""] ?? x.wanted}を選べない` : "必殺技を撃てない"}：{x.reason}</div>
                ))}
                {hold(false)}
              </div>
            </div>
          );
        })}
      </div>
    );
  };

  // 隣の列どうしで、同じターンは頭をそろえ、遅い行動は SHIFT 以上下げる。そのうえで対応する行を線で結ぶ
  const layout = () => {
    const tr = track.current, sv = svg.current; if (!tr || !sv) return;
    // 前回の線の層が大きいままだとスクロール範囲が残るので、測る前に潰す
    sv.setAttribute("width", "0"); sv.setAttribute("height", "0"); sv.innerHTML = "";
    tr.querySelectorAll<HTMLElement>(".turn").forEach((x) => (x.style.marginTop = ""));
    const colEl = (k: number) => tr.querySelector<HTMLElement>(`#chain-col-${k}`)!;
    const cons: [Element, Element][] = [], same: [HTMLElement, HTMLElement][] = [];
    for (let k = 1; k < cols.length; k++) {
      for (const r of cols[k].align ?? []) {
        if (r.o === null || r.t === null || Math.abs(r.dav ?? 0) < 0.05) continue;
        const a = tr.querySelector(`[data-row="${k - 1}-${r.o}"]`), b = tr.querySelector(`[data-row="${k}-${r.t}"]`);
        if (a && b) cons.push(r.dav! > 0 ? [a, b] : [b, a]);
      }
      const Ls = [...colEl(k - 1).querySelectorAll<HTMLElement>(".turn[data-k]")];
      const Rs = [...colEl(k).querySelectorAll<HTMLElement>(".turn[data-k]")];
      const A = Ls.map((x) => x.dataset.k), B = Rs.map((x) => x.dataset.k);
      const D = Array.from({ length: A.length + 1 }, () => new Int16Array(B.length + 1));
      for (let i = A.length - 1; i >= 0; i--) for (let j = B.length - 1; j >= 0; j--)
        D[i][j] = A[i] === B[j] ? D[i + 1][j + 1] + 1 : Math.max(D[i + 1][j], D[i][j + 1]);
      for (let i = 0, j = 0; i < A.length && j < B.length;) {
        if (A[i] === B[j]) { same.push([Ls[i], Rs[j]]); i++; j++; } else if (D[i + 1][j] >= D[i][j + 1]) i++; else j++;
      }
    }
    // 全列まとめて上から詰める：各パネルの上端を「満たすべき下限」の最小解として求める（押し下げの重ね掛けをしない）
    const panels: HTMLElement[] = [], idx = new Map<Element, number>();
    const prev: number[] = [], gap: number[] = [], hh: number[] = [], nat: number[] = [];
    let base = -Infinity;
    for (let k = 0; k < cols.length; k++) {
      const ps = [...colEl(k).querySelectorAll<HTMLElement>(".turn")];
      ps.forEach((x, j) => {
        const r = x.getBoundingClientRect(), n = panels.length;
        idx.set(x, n); panels.push(x); nat.push(r.top); hh.push(r.height);
        if (j) { prev.push(n - 1); gap.push(r.top - (nat[n - 1] + hh[n - 1])); } else { prev.push(-1); gap.push(0); base = Math.max(base, r.top); }
      });
    }
    // 同じターンは同じ高さ（隣どうしの対応を束ねる）
    const root = panels.map((_, i) => i);
    const find = (i: number): number => (root[i] === i ? i : (root[i] = find(root[i])));
    for (const [l, r] of same) root[find(idx.get(l)!)] = find(idx.get(r)!);
    const lo: [number, number, number][] = []; // top[b] >= top[a] + w
    panels.forEach((_, i) => { if (prev[i] >= 0) lo.push([prev[i], i, hh[prev[i]] + gap[i]]); });
    for (const [u, d] of cons) {
      const pu = u.closest(".turn")!, pd = d.closest(".turn")!;
      const a = idx.get(pu)!, b = idx.get(pd)!;
      lo.push([a, b, (u.getBoundingClientRect().top - nat[a]) + SHIFT - (d.getBoundingClientRect().top - nat[b])]);
    }
    const top = panels.map(() => base);
    for (let pass = 0; pass < 500; pass++) {
      let moved = false;
      for (const [a, b, w] of lo) {
        const g = find(b); if (g === find(a)) continue; // 同じ高さにそろえる組どうしは動かせない
        const need = top[find(a)] + w;
        if (need > top[g] + 0.5) { top[g] = need; moved = true; }
      }
      if (!moved) break;
    }
    panels.forEach((x, i) => {
      const t = top[find(i)];
      const natural = prev[i] >= 0 ? top[find(prev[i])] + hh[prev[i]] + gap[i] : nat[i];
      x.style.marginTop = `${Math.max(0, t - natural)}px`;
    });
    const B = tr.getBoundingClientRect();
    sv.setAttribute("width", String(tr.scrollWidth)); sv.setAttribute("height", String(B.height));
    let h = "";
    for (let k = 1; k < cols.length; k++) {
      const x1 = colEl(k - 1).getBoundingClientRect().right - B.left, x2 = colEl(k).getBoundingClientRect().left - B.left;
      for (const r of cols[k].align ?? []) {
        if (r.o === null || r.t === null) continue;
        const a = tr.querySelector(`[data-row="${k - 1}-${r.o}"]`), b = tr.querySelector(`[data-row="${k}-${r.t}"]`);
        if (!a || !b) continue;
        const p = a.getBoundingClientRect(), q = b.getBoundingClientRect();
        const y1 = p.top + p.height / 2 - B.top, y2 = q.top + q.height / 2 - B.top;
        const plain = !changedRow(k, r.t);
        const c = color(cols[k].route.timeline[r.t].actor);
        h += `<g opacity="${plain ? 0.45 : 1}"><line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${c}" stroke-width="${plain ? 1.2 : 2}"/>` +
          `<circle cx="${x1}" cy="${y1}" r="2.2" fill="${c}"/><circle cx="${x2}" cy="${y2}" r="2.2" fill="${c}"/></g>`;
      }
    }
    const ends = [...tr.querySelectorAll<HTMLElement>("[data-common-end]")];
    if (ends.length) {
      const y = Math.max(...ends.map((e) => e.getBoundingClientRect().bottom)) - B.top + 7;
      h += `<line x1="0" y1="${y}" x2="${tr.scrollWidth}" y2="${y}" stroke="#9aa0a8" stroke-width="1.2" stroke-dasharray="5 4"/>`;
    }
    sv.innerHTML = h;
  };
  useLayoutEffect(layout);
  useEffect(() => {
    const el = view.current; if (!el) return;
    const fit = () => setCw(Math.max(320, (el.clientWidth - GUT) / 2));
    fit();
    let w = el.clientWidth;
    const ro = new ResizeObserver(() => { if (el.clientWidth !== w) { w = el.clientWidth; fit(); } });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  // 列が増えたら、直前の列と最新の列が並ぶ位置へ送る
  useEffect(() => {
    const el = view.current; if (!el) return;
    const target = el.querySelector<HTMLElement>(`#chain-col-${Math.max(0, cols.length - 2)}`);
    if (target) el.scrollTo({ left: Math.max(0, Math.min(target.offsetLeft, el.scrollWidth - el.clientWidth)), behavior: "smooth" });
  }, [cols]);
  // 立ち絵の読み込みや開閉で列の高さが変わったら並べ直す（並べ直しても同じ結果なら止まる）
  useEffect(() => {
    const tr = track.current; if (!tr) return;
    let raf = 0;
    const ro = new ResizeObserver(() => { cancelAnimationFrame(raf); raf = requestAnimationFrame(layout); });
    tr.querySelectorAll(".turn").forEach((x) => ro.observe(x));
    return () => { ro.disconnect(); cancelAnimationFrame(raf); };
  });

  return (
    <div className="chain-view" ref={view}>
      <div className="chain-track" ref={track}>
        {cols.map((c, k) => (
          <div key={k} style={{ display: "contents" }}>
            {k > 0 && <div className="chain-gut" style={{ width: GUT }} />}
            {column(c, k)}
          </div>
        ))}
        <div className="chain-gut" style={{ width: GUT }} />
        <div className="chain-next">＋ 次の一手<br /><span className="muted small">右端の列の ▾ で<br />次に変える手を選ぶ</span></div>
        <svg className="cmp-svg" ref={svg} />
      </div>
    </div>
  );
}
