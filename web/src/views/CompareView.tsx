import { allyColors, runAllyElements } from "../components/Icons";
import { useEffect, useState } from "react";
import { api } from "../api";
import { useStore } from "../store";
import type { CompareResult, CompareRow } from "../types";
import { fmt } from "../util";
import { Timeline } from "./RunView";
import { BestCurveChart, type CurveSeries } from "../components/BestCurveChart";

const METRICS: { key: keyof CompareRow; label: string; digits?: number; lowerIsBetter?: boolean }[] = [
  { key: "clear_av", label: "達成AV", digits: 1, lowerIsBetter: true },
  { key: "rounds", label: "ラウンド", lowerIsBetter: true },
  { key: "actions", label: "味方・敵の行動数", lowerIsBetter: true },
  { key: "sp_used", label: "SP消費" },
  { key: "ult_count", label: "必殺技" },
  { key: "battles", label: "戦闘回数（探索）" },
  { key: "seconds", label: "探索時間（秒）", digits: 2 },
];

/** 条件スナップショットの欄名を日本語にする（よく変える欄だけ） */
const PATH_LABEL: Record<string, string> = {
  "solver.name": "ソルバー名", "solver.width": "ビーム幅", "solver.max_battles": "戦闘回数の上限",
  "solver.max_seconds": "時間の上限（秒）", "solver.max_depth": "上限行動数", "solver.max_time": "打ち切りAV",
  "solver.target_rounds": "目標ラウンド", "solver.crit_mode": "会心の扱い", "solver.score": "スコア",
  "solver.top_k": "候補数", "solver.workers": "並列数", "solver.party_id": "パーティ", "solver.enemy_lineup_id": "敵編成",
  "party.name": "パーティ名", "party.source": "読み込み元", "party.enka_file": "Enka ファイル",
  "party.profile_id": "取り込みデータ", "party.uid": "UID", "party.loadouts": "装備", "party.members": "メンバー", "party.order": "配置順", "lineup.name": "敵編成名",
};

const ENEMY_FIELD: Record<string, string> = {
  hp: "HP", spd: "速度", level: "Lv", max_toughness: "靭性", weaknesses: "弱点",
  flat_damage: "固定ダメージ", name: "名前",
};

const DECISION_KIND: Record<string, string> = {
  action: "行動の種類", ally_target: "味方の対象", attack_target: "攻撃の対象",
  "ally_target.skill": "戦闘スキルの味方の対象",
  "ally_target.memosprite_skill": "あたしが助ける！の対象",
  "attack_target.basic": "通常攻撃の対象", "attack_target.skill": "戦闘スキルの対象",
  "attack_target.enhanced_basic": "強化通常の対象",
};

function label(path: string) {
  if (PATH_LABEL[path]) return PATH_LABEL[path];
  if (path === "solver.decisions.ultimate_order") return "探索: 必殺技の順番";
  if (path === "solver.decisions.enemy_target") return "探索: 敵の狙い";
  const dc = /^solver\.decisions\.characters\.([^.]+)\.(.+)$/.exec(path);
  if (dc) return `探索: ${dc[1]} の${DECISION_KIND[dc[2]] ?? dc[2]}`;
  const m = /^lineup\.waves\[(\d+)\]\.enemies\[(\d+)\]\.(.+)$/.exec(path);
  if (m) {
    const f = m[3].startsWith("res.") ? `耐性 ${m[3].slice(4)}` : ENEMY_FIELD[m[3]] ?? m[3];
    return `W${Number(m[1]) + 1}E${Number(m[2]) + 1} ${f}`;
  }
  return path.replace(/^party\.deltas\./, "補正 ").replace(/^party\.techniques\./, "秘技 ");
}

function show(v: unknown) {
  if (v === undefined) return <span className="muted">（なし）</span>;
  if (v === null) return <span className="muted">―</span>;
  if (typeof v === "number") return fmt(v, 4);
  if (Array.isArray(v)) return v.join(", ") || <span className="muted">（空）</span>;
  return String(v);
}

function diffText(d: number | null | undefined, digits = 1) {
  if (d === null || d === undefined) return "";
  if (Math.abs(d) < 1e-9) return "±0";
  return `${d > 0 ? "+" : "−"}${fmt(Math.abs(d), digits)}`;
}

export function CompareView() {
  const ids = useStore((s) => s.compareIds);
  const runCache = useStore((s) => s.runCache);
  const loadRun = useStore((s) => s.loadRun);
  const select = useStore((s) => s.select);
  const log = useStore((s) => s.log);
  const [data, setData] = useState<CompareResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [zoom, setZoom] = useState(5);
  const [charts, setCharts] = useState(false);

  useEffect(() => {
    if (ids.length < 2) { setData(null); return; }
    let alive = true;
    api.compareRuns(ids).then((d) => { if (alive) { setData(d); setErr(null); } })
      .catch((e: Error) => { if (alive) { setErr(e.message); log("ERROR", `比較: ${e.message}`); } });
    ids.forEach((id) => void loadRun(id));
    return () => { alive = false; };
  }, [ids.join(",")]);

  if (ids.length < 2) {
    return <div className="view"><div className="view-head"><h2>Run の比較</h2></div>
      <p className="hint">左のツリーの「求解結果」で、Ctrl を押しながら Run を2つ以上クリックしてください。
        最初に選んだ Run を基準に差分を出します。</p></div>;
  }

  const routes = ids.map((id) => runCache[id]?.result?.routes[0]);
  const curveSeries: CurveSeries[] = ids.flatMap((id) => {
    const c = runCache[id]?.result?.curve;
    return c && c.points.length ? [{ id, label: `${id}  ${runCache[id]?.summary ?? ""}`, points: c.points, end: c.end_battles }] : [];
  });
  const noCurve = ids.filter((id) => runCache[id]?.result && !runCache[id]?.result?.curve);
  const maxAv = Math.max(0, ...routes.map((r) => (r ? Math.max(r.clear_av, ...r.timeline.map((e) => e.av)) : 0)));

  return (
    <div className="view">
      <div className="view-head">
        <h2>Run の比較</h2>
        <span className="muted">基準: {ids[0]}（差分は「各 Run − 基準」）</span>
      </div>
      {err && <div className="error-box">{err}</div>}

      {data && (
        <section className="card">
          <h3>指標</h3>
          <table className="cmp-table">
            <thead>
              <tr><th>指標</th>{data.runs.map((r) => (
                <th key={r.run_id}><button className="link" onClick={() => select({ kind: "run", id: r.run_id })}>{r.run_id}</button></th>
              ))}</tr>
            </thead>
            <tbody>
              {METRICS.map((m) => (
                <tr key={m.key}>
                  <td>{m.label}</td>
                  {data.runs.map((r, i) => {
                    const v = r[m.key] as number | null;
                    const d = r.diff[m.key as string];
                    const cls = i === 0 || d === null || d === undefined || Math.abs(d) < 1e-9 || !m.lowerIsBetter ? ""
                      : d < 0 ? "up" : "down";
                    return (
                      <td key={r.run_id} className={`num ${cls}`}>
                        {m.key === "clear_av" && v === null ? (r.outcome === "timeout" ? "時間切れ" : r.outcome ?? "―") : fmt(v, m.digits ?? 0)}
                        {i > 0 && d !== undefined && d !== null && <span className="muted"> ({diffText(d, m.digits ?? 0)})</span>}
                      </td>
                    );
                  })}
                </tr>
              ))}
              <tr><td>探索の打ち切り</td>{data.runs.map((r) => (
                <td key={r.run_id} className="muted">{r.truncated ? "あり" : "なし（閉じた）"}</td>
              ))}</tr>
            </tbody>
          </table>
        </section>
      )}

      {data && (
        <section className="card">
          <h3>条件の違い（実行時点のスナップショット）</h3>
          {data.condition_diff.length === 0 ? <p className="muted">条件はすべて同じです。</p> : (
            <table className="cmp-table">
              <thead><tr><th>項目</th>{data.runs.map((r) => <th key={r.run_id}>{r.run_id}</th>)}</tr></thead>
              <tbody>
                {data.condition_diff.map((c) => (
                  <tr key={c.path}>
                    <td title={c.path}>{label(c.path)}</td>
                    {c.values.map((v, i) => <td key={i} className="num">{show(v)}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}

      {curveSeries.length > 0 && (
        <section className="card">
          <div className="card-head"><h3>最速撃破AVの推移（重ね描き）</h3><span className="spacer" />
            <span className="muted">線は各 Run の探索終了で止まります</span></div>
          <BestCurveChart series={curveSeries} height={300} />
          {noCurve.length > 0 && <p className="muted small">推移の記録が無い Run（機能追加前に実行）: {noCurve.join(", ")}</p>}
        </section>
      )}

      <section className="card">
        <div className="card-head">
          <h3>タイムライン（第1候補を上下に並べる）</h3>
          <span className="spacer" />
          <label className="muted"><input type="checkbox" checked={charts} onChange={(e) => setCharts(e.target.checked)} /> 推移グラフも表示</label>
          <label className="zoom">拡大
            <input type="range" min={2} max={16} value={zoom} onChange={(e) => setZoom(Number(e.target.value))} />
          </label>
        </div>
        <div className="cmp-timelines">
          {ids.map((id, i) => {
            const route = routes[i];
            return (
              <div key={id} className="cmp-timeline">
                <div className="cmp-timeline-head">
                  <b>{id}</b>
                  <span className="muted">{runCache[id]?.summary}</span>
                  {route && <span className="pill">{route.outcome === "victory" ? `${fmt(route.clear_av)} AV` : route.outcome}</span>}
                </div>
                {route ? <Timeline route={route} zoom={zoom} minAv={maxAv} charts={charts}
                  colors={allyColors(runAllyElements(route.units.allies, runCache[id]?.snapshot?.party?.records))} />
                  : <div className="muted">読み込み中、または結果がありません</div>}
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
