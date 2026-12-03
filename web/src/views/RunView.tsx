import { useMemo, useState } from "react";
import { SpBadge } from "../components/Badges";
import { BestCurveChart, curveSummary } from "../components/BestCurveChart";
import { ENEMY_COLOR, allyColors, runAllyElements, Info, UnitIcon, assetUrl, useAsset } from "../components/Icons";
import { useStore } from "../store";
import type { Route, TimelineEntry } from "../types";
import { ACTION_LABEL, actionKind, avDiff, fmt, unitName } from "../util";
import { StepCard } from "./StepEditor";

const LANE_H = 30;
const LABEL_W = 96;
const ICON = 22;
const CHART_H = 80;


function Marker({ kind, x, y, selected, color }: { kind: string; x: number; y: number; selected: boolean; color?: string }) {
  const s = selected ? 8 : 6.5;
  const cls = `mk mk-${kind}${selected ? " mk-sel" : ""}`;
  const style = color ? { fill: color } : undefined;
  switch (kind) {
    case "skill": return <rect className={cls} style={style} x={x - s} y={y - s} width={s * 2} height={s * 2} rx={2} />;
    case "ultimate": {
      const pts = Array.from({ length: 10 }, (_, i) => {
        const r = i % 2 === 0 ? s * 1.5 : s * 0.65;
        const a = (Math.PI / 5) * i - Math.PI / 2;
        return `${x + r * Math.cos(a)},${y + r * Math.sin(a)}`;
      }).join(" ");
      return <polygon className={cls} style={style} points={pts} />;
    }
    case "follow_up": return <polygon className={cls} style={style} points={`${x},${y - s * 1.2} ${x + s * 1.1},${y + s * 0.8} ${x - s * 1.1},${y + s * 0.8}`} />;
    case "enemy": return <polygon className={cls} style={style} points={`${x},${y - s * 1.2} ${x + s * 1.1},${y} ${x},${y + s * 1.2} ${x - s * 1.1},${y}`} />;
    case "basic": return <circle className={cls} style={style} cx={x} cy={y} r={s} />;
    default: return <circle className={cls} style={style} cx={x} cy={y} r={s * 0.75} />;
  }
}

function shortName(n: string): string {
  return n.length > 5 ? `${n.slice(0, 5)}…` : n;
}

/** タイムラインのレーン頭の顔（SVG 内）。画像が無ければ色付きの丸に頭文字 */
function LaneIcon({ name, x, y, color, enemy }: { name: string; x: number; y: number; color: string; enemy: boolean }) {
  const url = enemy ? null : assetUrl("unit", name);
  const st = useAsset(url);
  const r = ICON / 2;
  const id = `lane-clip-${name.replace(/[^A-Za-z0-9_-]/g, "_")}-${Math.round(y)}`;
  if (st === "ok" && url) {
    return (
      <g>
        <defs><clipPath id={id}><circle cx={x + r} cy={y + r} r={r} /></clipPath></defs>
        <image href={url} x={x} y={y} width={ICON} height={ICON} clipPath={`url(#${id})`} />
        <circle cx={x + r} cy={y + r} r={r - 0.5} fill="none" stroke={color} strokeWidth={1.5} />
      </g>
    );
  }
  const text = enemy ? (/E(\d+)$/.exec(name)?.[1] ?? "E") : unitName(name).slice(0, 1);
  return (
    <g>
      {enemy
        ? <polygon points={`${x + r},${y} ${x + ICON},${y + r} ${x + r},${y + ICON} ${x},${y + r}`} fill="#2c2f35" stroke={color} />
        : <circle cx={x + r} cy={y + r} r={r - 0.5} fill={color} />}
      <text x={x + r} y={y + r + 4} textAnchor="middle" className="lane-icon-text">{text}</text>
    </g>
  );
}

export function Timeline({ route, zoom, entryIndex = null, onSelect, minAv = 0, charts = true, colors }: {
  route: Route; zoom: number; entryIndex?: number | null; onSelect?: (i: number) => void;
  minAv?: number; charts?: boolean; colors?: string[];
}) {
  const setEntry = (i: number) => onSelect?.(i);
  const allies = route.units.allies;
  const allyCol = colors ?? allyColors(allies.map(() => null));
  const enemies = route.units.enemies.flat();
  const enemySet = new Set(enemies);
  const acts = route.timeline.filter((e) => e.actor);
  const countdowns = [...new Set(acts.filter((e) => e.turn_kind === "countdown").map((e) => e.actor))];
  const lanes = [...allies, ...(route.units.memosprites ?? []), ...enemies, ...countdowns];
  const maxAv = Math.max(route.clear_av, ...acts.map((e) => e.av), 10, minAv);
  const W = LABEL_W + maxAv * zoom + 60;
  const X = (av: number) => LABEL_W + av * zoom;
  const lanesH = lanes.length * LANE_H + 20;

  // 同じレーン・同じ AV に重なる行動（0 AV の必殺技や追撃）は横にずらす
  const offsets = new Map<number, number>();
  const seen = new Map<string, number>();
  for (const e of acts) {
    const k = `${e.actor}@${e.av}`;
    const n = seen.get(k) ?? 0;
    offsets.set(e.index, n);
    seen.set(k, n + 1);
  }

  // 行動短縮: 行動の前後で残りAVが減ったユニット（ダンスや鷹の前倒し、速度アップ）
  const advances: { key: string; lane: number; x: number; from: number; to: number }[] = [];
  for (const e of acts) {
    if (!e.after) continue;
    const prev = [...e.before.allies, ...e.before.enemies];
    for (const u of [...e.after.allies, ...e.after.enemies]) {
      const b = prev.find((p) => p.name === u.name && p.side === u.side)?.av_remaining;
      const a = u.av_remaining;
      if (b === null || b === undefined || a === null || !(a < b - 0.05)) continue;
      const lane = lanes.indexOf(u.name);
      if (lane < 0) continue;
      advances.push({ key: `${e.index}-${u.name}`, lane, x: X(e.av) + (offsets.get(e.index) ?? 0) * 11, from: b, to: a });
    }
  }

  // Wave 切替の位置
  const waveLines: { av: number; wave: number }[] = [];
  let lastWave = 1;
  for (const e of route.timeline) {
    const first = e.before.enemies[0]?.name ?? "";
    const m = /^W(\d+)/.exec(first);
    const w = m ? Number(m[1]) : 1;
    if (w > lastWave) { waveLines.push({ av: e.av, wave: w }); lastWave = w; }
  }

  // チャート用の系列
  const pts = acts.map((e) => ({ e, x: X(e.av), after: e.after ?? e.before }));
  const spMax = 5;
  const chartTop = lanesH + 10;
  const spY = (v: number) => chartTop + CHART_H - (v / spMax) * (CHART_H - 10);
  // EP はキャラごとに1段（スモールマルチプル）。段の並びと顔はレーンと同じ
  const epTop = chartTop + CHART_H + 24;
  const EP_ROW = 34, EP_GAP = 8, EP_HEAD = 18;
  const epRowTop = (i: number) => epTop + EP_HEAD + i * (EP_ROW + EP_GAP);
  const epY = (i: number, r: number) => epRowTop(i) + EP_ROW - r * EP_ROW;
  const hpTop = epRowTop(allies.length) + 16;
  const hpY = (r: number) => hpTop + CHART_H - r * (CHART_H - 10);
  const H = charts ? hpTop + CHART_H + 24 : lanesH + 10;

  const stepPath = (vals: { x: number; y: number }[]) => {
    if (!vals.length) return "";
    let d = `M${LABEL_W},${vals[0].y}`;
    for (const v of vals) d += ` H${v.x} V${v.y}`;
    return d + ` H${X(maxAv)}`;
  };

  const spSeries = pts.map((p) => ({ x: p.x, y: spY(Number(p.e.sp_after) || 0) }));
  const epSeries = allies.map((name, i) => pts.map((p) => {
    const u = p.after.allies.find((a) => a.name === name);
    const r = u && u.max_energy ? Math.min(1, (u.energy ?? 0) / u.max_energy) : 0;
    return { x: p.x, y: epY(i, r) };
  }));
  const hpSeries = pts.map((p) => {
    const es = p.after.enemies;
    const max = es.reduce((a, u) => a + u.max_hp, 0);
    const cur = es.reduce((a, u) => a + Math.max(0, u.hp), 0);
    return { x: p.x, y: hpY(max > 0 ? cur / max : 0) };
  });
  const tSeries = pts.map((p) => {
    const es = p.after.enemies.filter((u) => (u.max_toughness ?? 0) > 0);
    const max = es.reduce((a, u) => a + (u.max_toughness ?? 0), 0);
    const cur = es.reduce((a, u) => a + Math.max(0, u.toughness ?? 0), 0);
    return { x: p.x, y: hpY(max > 0 ? cur / max : 0) };
  });

  return (
    <div className="timeline-scroll">
      <svg width={W} height={H} className="timeline">
        {/* 背景のラウンド帯 */}
        {[0, ...route.round_boundaries].map((b, i, arr) => {
          const end = arr[i + 1] ?? maxAv + 60 / zoom;
          return i % 2 === 1 ? <rect key={b} x={X(b)} y={0} width={(end - b) * zoom} height={H} className="round-band" /> : null;
        })}
        {/* レーン */}
        {lanes.map((name, i) => (
          <g key={name}>
            <line x1={LABEL_W} x2={W} y1={20 + i * LANE_H + LANE_H / 2} y2={20 + i * LANE_H + LANE_H / 2} className="lane-line" />
            <LaneIcon name={name} x={6} y={20 + i * LANE_H + (LANE_H - ICON) / 2}
              color={enemySet.has(name) ? ENEMY_COLOR : allyCol[allies.indexOf(name)] ?? "#8a8f98"} enemy={enemySet.has(name)} />
            <text x={6 + ICON + 5} y={20 + i * LANE_H + LANE_H / 2 + 4} className={`lane-label ${enemySet.has(name) ? "enemy" : "ally"}`}>
              <title>{unitName(name)}</title>{shortName(unitName(name))}</text>
          </g>
        ))}
        {/* 軸目盛り */}
        {Array.from({ length: Math.floor(maxAv / 25) + 1 }, (_, i) => i * 25).map((av) => (
          <text key={av} x={X(av)} y={12} className="tick">{av}</text>
        ))}
        {/* ラウンド区切り */}
        {route.round_boundaries.filter((b) => b <= maxAv + 1).map((b, i) => (
          <g key={b}>
            <line x1={X(b)} x2={X(b)} y1={14} y2={H} className="round-line" />
            <text x={X(b) + 4} y={lanesH + 4} className="round-label">R{i + 2}</text>
          </g>
        ))}
        <text x={LABEL_W + 4} y={lanesH + 4} className="round-label">R1</text>
        {waveLines.map((w) => (
          <g key={w.wave}>
            <line x1={X(w.av)} x2={X(w.av)} y1={14} y2={H} className="wave-line" />
            <text x={X(w.av) + 4} y={26} className="wave-label">Wave {w.wave}</text>
          </g>
        ))}
        {/* 撃破ライン */}
        <line x1={X(route.clear_av)} x2={X(route.clear_av)} y1={14} y2={lanesH} className={`clear-line ${route.outcome}`} />
        {/* 行動マーカー */}
        {acts.map((e) => {
          const lane = lanes.indexOf(e.actor);
          if (lane < 0) return null;
          const kind = actionKind(e.action, enemySet.has(e.actor));
          const x = X(e.av) + (offsets.get(e.index) ?? 0) * 11;
          const y = 20 + lane * LANE_H + LANE_H / 2;
          const sd = Number(e.sp_delta) || 0;
          const ai = allies.indexOf(e.actor);
          return (
            <g key={e.index} className="mk-g" onClick={() => setEntry(e.index)}>
              <title>{`${fmt(e.av)} AV  ${unitName(e.actor)} ${e.action_label || (ACTION_LABEL[e.action] ?? e.action)}${e.damage ? `  ${fmt(e.damage, 0)} ダメ` : ""}`}</title>
              <Marker kind={kind} x={x} y={y} selected={entryIndex === e.index}
                color={ai >= 0 ? allyCol[ai] : undefined} />
              {sd !== 0 && (
                <text x={x} y={y - 10} className={`sp-mark ${sd > 0 ? "sp-up" : "sp-down"}`}>{sd > 0 ? "+" : "−"}</text>
              )}
            </g>
          );
        })}
        {/* 行動短縮の矢印（左向き＝行動順が早まった） */}
        {advances.map((v) => {
          const y = 20 + v.lane * LANE_H + LANE_H / 2 + 9;
          return (
            <g key={v.key} className="adv-mark">
              <title>{`行動順が早まった  残り ${fmt(v.from, 1)} → ${fmt(v.to, 1)} AV`}</title>
              <path d={`M${v.x - 7},${y} H${v.x + 5} M${v.x - 7},${y} l4,-3 M${v.x - 7},${y} l4,3`} />
            </g>
          );
        })}
        {/* 選択中の縦線 */}
        {entryIndex !== null && route.timeline[entryIndex] && (
          <line x1={X(route.timeline[entryIndex].av)} x2={X(route.timeline[entryIndex].av)} y1={14} y2={H} className="sel-line" />
        )}

        {charts && <>
        {/* SP 推移 */}
        <text x={8} y={chartTop + 14} className="chart-title">SP</text>
        {[0, 1, 2, 3, 4, 5].map((v) => (
          <line key={v} x1={LABEL_W} x2={W} y1={spY(v)} y2={spY(v)} className="grid" />
        ))}
        <text x={LABEL_W - 16} y={spY(5) + 4} className="tick">5</text>
        <text x={LABEL_W - 16} y={spY(0) + 4} className="tick">0</text>
        <path d={stepPath(spSeries)} className="sp-path" />

        {/* EP 推移 */}
        <text x={8} y={epTop + 12} className="chart-title">EP</text>
        <text x={34} y={epTop + 12} className="legend">★＝必殺技</text>
        {allies.map((a, i) => {
          const c = allyCol[i];
          const top = epRowTop(i);
          const d = stepPath(epSeries[i]);
          return (
            <g key={a}>
              <LaneIcon name={a} x={6} y={top + (EP_ROW - ICON) / 2} color={c} enemy={false} />
              <text x={6 + ICON + 5} y={top + EP_ROW / 2 + 4} className="lane-label ally">{shortName(unitName(a))}</text>
              <line x1={LABEL_W} x2={W} y1={top} y2={top} className="grid full" />
              <line x1={LABEL_W} x2={W} y1={top + EP_ROW} y2={top + EP_ROW} className="grid" />
              <path d={`${d} V${top + EP_ROW} H${LABEL_W} Z`} style={{ fill: c }} className="ep-area" />
              <path d={d} className="ep-path" style={{ stroke: c }} />
              {acts.filter((e) => e.actor === a && e.action === "ultimate").map((e) => (
                <text key={e.index} x={X(e.av) + (offsets.get(e.index) ?? 0) * 11} y={top + 9} className="ep-ult"
                  style={{ fill: c }} textAnchor="middle">★<title>{`${fmt(e.av)} AV  必殺技`}</title></text>
              ))}
            </g>
          );
        })}

        {/* 敵HP・靭性 */}
        <text x={8} y={hpTop + 14} className="chart-title">敵HP（現Wave）</text>
        <text x={8} y={hpTop + 30} className="legend toughness">┄ 靭性</text>
        <line x1={LABEL_W} x2={W} y1={hpY(1)} y2={hpY(1)} className="grid" />
        <line x1={LABEL_W} x2={W} y1={hpY(0)} y2={hpY(0)} className="grid" />
        <path d={stepPath(hpSeries)} className="hp-path" />
        <path d={stepPath(tSeries)} className="tough-path" />
        </>}
      </svg>
    </div>
  );
}

export function RunView({ runId }: { runId: string }) {
  const run = useStore((s) => s.runCache[runId]);
  const runs = useStore((s) => s.runs);
  const routeIndex = useStore((s) => s.routeIndex);
  const setRoute = useStore((s) => s.setRoute);
  const entryIndex = useStore((s) => s.entryIndex);
  const setEntry = useStore((s) => s.setEntry);
  const setCompare = useStore((s) => s.setCompare);
  const select = useStore((s) => s.select);
  const [zoom, setZoom] = useState(6);
  const route = run?.result?.routes[routeIndex];
  const liveCurve = useStore((s) => s.liveCurves[runId]);
  const progress = useStore((s) => s.progress);

  const others = useMemo(() => runs.filter((r) => r.run_id !== runId && r.best_clear_av !== null).slice(0, 6), [runs, runId]);

  if (!run) return <div className="empty">読み込み中…</div>;
  if (run.status === "running") {
    const pts = liveCurve?.points ?? [];
    const end = Math.max(liveCurve?.end_battles ?? 0, progress?.run_id === runId ? progress.battles : 0);
    return (
      <div className="view run-view">
        <div className="view-head">
          <h2>{run.run_id}</h2>
          <span className="pill"><span className="spinner" /> 探索中</span>
          {pts.length > 0 && <span className="outcome victory">現在の最速 {fmt(pts[pts.length - 1][1])} AV</span>}
        </div>
        <div className="run-sub"><span className="muted">{run.summary}</span></div>
        <section className="card">
          <div className="card-head"><h3>最速撃破AVの推移</h3>
            <Info>横軸は探索で走らせた戦闘の累計、縦軸はその時点までに見つかった最速の撃破AVです（小さいほど速い）。
              探索が終わると、結果のタイムラインに切り替わります。詳しい進捗とログは下のコンソールにあります。</Info>
            <span className="spacer" />
            <span className="muted">{curveSummary(pts, end)}</span></div>
          {pts.length > 0
            ? <BestCurveChart series={[{ id: runId, label: run.run_id, points: pts, end, live: true }]} height={300} />
            : <div className="empty">撃破できた戦闘が見つかると、ここに階段状のグラフが伸びていきます。</div>}
        </section>
      </div>
    );
  }
  if (run.status === "failed") return <div className="view"><div className="error-box">失敗しました: {run.error}</div></div>;
  if (!route) return <div className="empty">結果がありません</div>;
  const colors = allyColors(runAllyElements(route.units.allies, run.snapshot?.party?.records));
  const st = run.result!.stats;

  return (
    <div className="view run-view">
      <div className="view-head">
        <h2>{run.run_id}</h2>
        <span className="muted run-summary" title={run.summary}>{run.summary}</span>
      </div>
      <div className="kpi-row">
        <div className={`kpi kpi-main ${route.outcome}`}>
          <span className="kpi-label">{route.outcome === "victory" ? "撃破" : "結果"}</span>
          <span className="kpi-value">{route.outcome === "victory" ? fmt(route.clear_av) : route.outcome === "timeout" ? "時間切れ" : "全滅"}</span>
          {route.outcome === "victory" && <span className="kpi-unit">AV</span>}
        </div>
        <div className="kpi-meta">
          {run.derived_from ? (
            <span className="pill" title="手順エディタで変更して保存した Run です（探索はしていません）">
              手順編集：{run.derived_from.run_id} ＋{run.derived_from.edits}手（元 {fmt(run.derived_from.base_clear_av)} AV）</span>
          ) : (<>
          <span className={`pill ${st.truncated ? "pill-warn" : "pill-ok"}`}
            title={st.truncated ? "探索を打ち切ったので、もっと速い手順が残っている可能性があります"
              : "探索が閉じました。表示精度0.1AVで、これが最小です"}>
            {st.truncated ? "打ち切り" : "最適"}</span>
          {st.cancelled && <span className="pill pill-warn">停止</span>}
          <span className="muted">戦闘 {fmt(st.battles, 0)} 回 ・ {st.seconds} 秒 ・ 深さ {st.depth}</span>
          </>)}
          {st.kit_default_av !== null && (
            <span className="muted">キット既定の方針: {st.kit_default_outcome === "victory" ? `${fmt(st.kit_default_av)} AV` : st.kit_default_outcome}
              {route.outcome === "victory" && st.kit_default_outcome === "victory" ? `（${avDiff(route.clear_av, st.kit_default_av)} AV）` : ""}</span>
          )}
        </div>
      </div>

      <CurveCard runId={runId} />

      <div className="route-tabs">
        {run.result!.routes.map((r, i) => (
          <button key={i} className={`route-tab ${i === routeIndex ? "active" : ""}`} onClick={() => setRoute(i)}>
            第{i + 1}候補 <b>{r.outcome === "victory" ? `${fmt(r.clear_av)} AV` : r.outcome}</b>
            {i > 0 && run.result!.routes[0].outcome === "victory" && r.outcome === "victory" &&
              <span className="muted"> ({avDiff(r.clear_av, run.result!.routes[0].clear_av)})</span>}
          </button>
        ))}
        <span className="spacer" />
        <label className="zoom" title="タイムラインの横方向の拡大">拡大
          <input type="range" min={2} max={16} value={zoom} onChange={(e) => setZoom(Number(e.target.value))} />
        </label>
      </div>

      <Timeline route={route} zoom={zoom} entryIndex={entryIndex} onSelect={setEntry} colors={colors} />

      <div className="legend-row">
        <span><svg width="14" height="14"><circle cx="7" cy="7" r="5" className="mk mk-basic" /></svg> 通常攻撃</span>
        <span><svg width="14" height="14"><rect x="2" y="2" width="10" height="10" className="mk mk-skill" /></svg> 戦闘スキル</span>
        <span><svg width="14" height="14"><polygon points="7,1 9,6 14,6 10,9 11,14 7,11 3,14 4,9 0,6 5,6" className="mk mk-ultimate" /></svg> 必殺技</span>
        <span><svg width="14" height="14"><polygon points="7,1 13,12 1,12" className="mk mk-follow_up" /></svg> 追加攻撃</span>
        <span><svg width="14" height="14"><polygon points="7,1 13,7 7,13 1,7" className="mk mk-enemy" /></svg> 敵の行動</span>
        <span><SpBadge delta={1} /> <SpBadge delta={-1} /></span>
        <span className="muted">形＝行動の種類、色＝誰の行動か</span>
      </div>

      <StepCard runId={runId} routeIndex={routeIndex} route={route} colors={colors} />

      {others.length > 0 && (
        <section className="card">
          <div className="card-head"><h3>他の Run との比較</h3>
            <Info>行をクリックで開きます。「並べて比較」でタイムラインを上下に並べます。</Info></div>
          <table className="cmp-table">
            <thead><tr><th>Run</th><th>設定</th><th>達成AV</th><th>差分（この Run − 相手）</th><th /></tr></thead>
            <tbody>
              {others.map((o) => (
                <tr key={o.run_id} onClick={() => select({ kind: "run", id: o.run_id })} className="clickable">
                  <td>{o.run_id}</td><td className="muted">{o.summary}</td>
                  <td className="num">{fmt(o.best_clear_av)}</td>
                  <td className="num">{avDiff(run.best_clear_av, o.best_clear_av)}</td>
                  <td><button className="small" onClick={(e) => {
                    e.stopPropagation(); setCompare([runId, o.run_id]); select({ kind: "compare" });
                  }}>並べて比較</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}

/** 終了した Run の推移。Run に保存した推移を優先し、無ければこのセッションで受けた分を使う */
function CurveCard({ runId }: { runId: string }) {
  const run = useStore((s) => s.runCache[runId]);
  const live = useStore((s) => s.liveCurves[runId]);
  const [open, setOpen] = useState(false);
  const curve = run?.result?.curve ?? (live && live.points.length ? live : null);
  return (
    <section className="card">
      <div className="card-head">
        <button className="icon-btn" onClick={() => setOpen(!open)} title="折りたたみ">{open ? "▾" : "▸"}</button>
        <h3>最速撃破AVの推移</h3><span className="spacer" />
        {curve && <span className="muted">{curveSummary(curve.points, curve.end_battles)}</span>}
      </div>
      {open && (curve
        ? (curve.points.length > 0
          ? <BestCurveChart series={[{ id: runId, label: runId, points: curve.points, end: curve.end_battles }]} height={240} />
          : <p className="muted">撃破できた戦闘がありませんでした。</p>)
        : <p className="muted">この Run は推移を記録していません（推移グラフを追加する前に実行した Run です）。</p>)}
    </section>
  );
}

/** ターンごとに1行。主行動の左に行動前、右に行動後の必殺技・追加攻撃を並べる */
const PRE_PHASES = new Set(["start", "start_buff_tick", "pre_action_ultimate"]);

interface TurnGroup { key: string; owner: string; av: number; pre: TimelineEntry[]; main: TimelineEntry[]; post: TimelineEntry[] }

function groupTurns(route: Route): TurnGroup[] {
  const groups: TurnGroup[] = [];
  for (const e of route.timeline) {
    if (!e.actor || e.depth !== 0) continue;
    // turn_id の無い古い結果は「同じ持ち主・同じAV」をひとまとまりにする
    const key = e.turn_id !== undefined && e.turn_id !== "" ? `t${e.turn_id}` : `${e.turn_owner || e.actor}@${e.av}`;
    let g = groups[groups.length - 1];
    if (!g || g.key !== key) {
      g = { key, owner: e.turn_owner || e.actor, av: e.av, pre: [], main: [], post: [] };
      groups.push(g);
    }
    if (e.turn_phase === "main_action" && e.actor === g.owner) g.main.push(e);
    else if (PRE_PHASES.has(e.turn_phase) || (g.main.length === 0 && e.turn_phase !== "reaction")) g.pre.push(e);
    else g.post.push(e);
  }
  return groups;
}

export function TurnSequence({ route, colors }: { route: Route; colors: string[] }) {
  const enemies = new Set(route.units.enemies.flat());
  const allies = route.units.allies;
  const color = (name: string) => {
    const i = allies.indexOf(name);
    return i >= 0 ? colors[i] : enemies.has(name) ? ENEMY_COLOR : "#8a8f98";
  };
  return (
    <div className="turn-seq">
      {groupTurns(route).map((g) => (
        <div key={g.key} className={`turn ${enemies.has(g.owner) ? "enemy" : ""}`}>
          <TurnHead owner={g.owner} av={g.av} color={color(g.owner)} enemy={enemies.has(g.owner)} />
          <div className="turn-lines">
            {[...g.pre, ...g.main, ...g.post].map((e) => (
              <SeqItem key={e.index} e={e} enemy={enemies.has(e.actor)} color={color(e.actor)}
                main={g.main.includes(e)} />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

/** ターンの見出し: 経過AV・ターン主の名前・横長に切り抜いた立ち絵 */
export function TurnHead({ owner, av, color, enemy }: { owner: string; av: number; color: string; enemy: boolean }) {
  const url = enemy ? null : assetUrl("preview", owner);
  const st = useAsset(url);
  return (
    <div className={`turn-head ${enemy ? "enemy" : ""}`} style={{ ["--c" as string]: color }}>
      {st === "ok" && url && <img className="turn-art" src={url} alt="" />}
      {enemy && <span className="turn-ediam">◆</span>}
      <span className="turn-av">{fmt(av)} AV</span>
      <span className="turn-owner" title={owner}>{unitName(owner)}</span>
    </div>
  );
}

/** ターン中の1行動。ターン主の行動はキャラ色の帯と太字、割り込みは普通の文字 */
function SeqItem({ e, enemy, color, main }: { e: TimelineEntry; enemy: boolean; color: string; main: boolean }) {
  const entryIndex = useStore((s) => s.entryIndex);
  const setEntry = useStore((s) => s.setEntry);
  return (
    <button className={`turn-line ${main ? "main" : ""} ${entryIndex === e.index ? "sel" : ""}`}
      style={{ ["--c" as string]: color }} onClick={() => setEntry(e.index)} title={unitName(e.actor)}>
      <UnitIcon name={e.actor} size={18} color={color} enemy={enemy} />
      <span className="turn-act">{e.action_label || (ACTION_LABEL[e.action] ?? e.action)}</span>
      {!enemy && Number(e.sp_delta) !== 0 && <SpBadge delta={e.sp_delta} />}
    </button>
  );
}
