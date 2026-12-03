import { useEffect } from "react";
import { useStore } from "../store";
import type { TimelineEntry, UnitState } from "../types";
import { ACTION_LABEL, buffName, fmt, fmtChange, pct, statEffectLabel, unitName, unitNames } from "../util";
import { DeltaBar, ElementBadge, SpBadge } from "./Badges";
import { PARTY_INSPECTOR_ID } from "../views/PartyView";
import { ENEMY_COLOR, UnitIcon, allyColors, runAllyElements } from "./Icons";

const COEFF_LABEL: Record<string, string> = {
  crit: "会心", boost: "与ダメ", def: "防御", res: "耐性", vuln: "被ダメ", broken: "撃破状態",
};

const KIND_LABEL: Record<string, string> = { main: "本体", additional: "付加", true: "確定", extra: "追加" };

/** バフ欄で閉じたキャラ（行動を切り替えても維持） */
const closedBuffUnits = new Set<string>();

/** バフ一覧: 名前・効果（エンジン上の数値、層数を掛けた合計）・層数・残りターン */
function BuffTable({ u }: { u: UnitState }) {
  if (!u.buffs.length) return <div className="muted buff-none">なし</div>;
  return (
    <table className="kv buff-table">
      <colgroup>
        <col className="c-name" /><col className="c-eff" /><col className="c-stk" /><col className="c-dur" />
      </colgroup>
      <tbody>
        {u.buffs.map((b, i) => {
          const effs = b.effects === undefined ? []
            : Object.entries(b.effects).map(([k, v]) => statEffectLabel(k, v));
          return (
            <tr key={`${b.name}-${i}`}>
              <td className="buff-name">{buffName(b.name)}</td>
              <td>{effs.length ? effs.map((e) => <div key={e}>{e}</div>) : "―"}</td>
              <td className="num">{b.stacks}</td>
              <td className="num">{b.duration === null ? "∞" : `${b.duration}T`}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** 敵HPの割合を「99.9%→95.0%」の形で。表示の桁で同じなら1つだけ */
function pctChange(before: number, after: number, max: number): string {
  const b = pct(max ? before / max : 0), a = pct(max ? after / max : 0);
  return b === a ? a : `${b}→${a}`;
}

function EntryDetail({ e, enemyNames, allyColor }: { e: TimelineEntry; enemyNames: Set<string>; allyColor: Map<string, string> }) {
  const after = e.after ?? e.before;
  const before = e.before;
  // 行動前の同じユニット（Wave の入れ替わりで居なければ undefined）
  const beforeOf = (u: UnitState) =>
    [...before.allies, ...before.enemies].find((x) => x.name === u.name && x.side === u.side);
  const isEnemy = enemyNames.has(e.actor);
  const coeffs = Object.entries(e.dmg_coeffs).filter(([, v]) => typeof v === "number");
  const product = coeffs.reduce((a, [, v]) => a * (v as number), 1);
  const colorOf = (name: string) => allyColor.get(name) ?? ENEMY_COLOR;
  const avTable = [...after.allies, ...after.enemies]
    .filter((u) => u.alive && u.av_remaining !== null)
    .sort((a, b) => (a.av_remaining ?? 0) - (b.av_remaining ?? 0));

  return (
    <>
      <div className="insp-head">
        <div className="insp-title">
          <UnitIcon name={e.actor} size={30} color={colorOf(e.actor)} enemy={isEnemy} />
          <b title={e.actor}>{unitName(e.actor)}</b> {e.action_label || (ACTION_LABEL[e.action] ?? e.action)}
          {!isEnemy && <SpBadge delta={e.sp_delta} />}
        </div>
        <div className="muted">ステップ #{e.index} ・ {fmt(e.av)} AV ・ R{e.round + 1}
          {e.depth > 0 ? ` ・ 割り込み(深さ${e.depth})` : ""}</div>
        {e.target && <div className="muted">対象: {unitNames(e.target)}</div>}
      </div>

      <section className="insp-sec">
        <h4>{isEnemy ? "味方への被ダメージ" : "与ダメージ"}</h4>
        <div className="big-num">{e.damage ? fmt(e.damage, 0) : "―"}</div>
        {(e.damage_parts ?? []).length > 1 && (
          <table className="kv">
            <tbody>
              {e.damage_parts.map((p, i) => (
                <tr key={i}><td>{unitName(p.target)}</td><td className="muted">{KIND_LABEL[p.kind] ?? p.kind}</td>
                  <td className="num">{fmt(p.value, 0)}</td></tr>
              ))}
            </tbody>
          </table>
        )}
        {coeffs.length > 0 && <h4 style={{ marginTop: 6 }}>ダメージ係数（主対象）</h4>}
        {coeffs.length > 0 && (
          <table className="kv">
            <tbody>
              {coeffs.map(([k, v]) => (
                <tr key={k}><td>× {COEFF_LABEL[k] ?? k}</td><td className="num">{(v as number).toFixed(4)}</td></tr>
              ))}
              <tr className="total"><td>係数の積</td><td className="num">{product.toFixed(4)}</td></tr>
            </tbody>
          </table>
        )}
        {e.toughness_dealt > 0 && <div className="muted">削靭 {fmt(e.toughness_dealt)}{e.broke ? " ・ 弱点撃破！" : ""}</div>}
        {e.healing > 0 && <div className="muted">回復 {fmt(e.healing, 0)}</div>}
      </section>

      <section className="insp-sec">
        <h4>SP / EP（行動前→行動後）</h4>
        <div className="sp-pips">
          {Array.from({ length: 5 }, (_, i) => {
            const b = Number(before.sp), a = Number(after.sp);
            const cls = i < Math.min(a, b) ? "on" : i < a ? "up" : i < b ? "down" : "";
            return <span key={i} className={`pip ${cls}`} />;
          })}
          <span className="muted"> {fmtChange(Number(before.sp), Number(after.sp))} / 5</span>
        </div>
        {after.allies.filter((u) => u.max_energy !== undefined).map((u) => {
          const b = beforeOf(u)?.energy ?? u.energy ?? 0;
          return (
            <div className="unit-row" key={u.name} style={{ ["--ally" as string]: colorOf(u.name) }}>
              <span className="unit-name" title={u.name}><UnitIcon name={u.name} size={18} color={colorOf(u.name)} />{unitName(u.name)}</span>
              <DeltaBar before={b} after={u.energy ?? 0} max={u.max_energy ?? 1} cls="ep" />
              <span className="num small">{fmtChange(b, u.energy)}/{u.max_energy}</span>
            </div>
          );
        })}
      </section>

      <section className="insp-sec">
        <h4>敵の残りHP・靭性（行動前→行動後）</h4>
        {after.enemies.map((u) => {
          const p = beforeOf(u);
          const hpB = Math.max(0, p?.hp ?? u.hp), hpA = Math.max(0, u.hp);
          const tB = p?.toughness ?? u.toughness ?? 0, tA = u.toughness ?? 0;
          return (
            <div key={u.name} className="enemy-block">
              <div className="unit-row">
                <span className="unit-name">{unitName(u.name)}{u.broken && <span className="tag tag-broken">撃破中</span>}{!u.alive && <span className="tag tag-dead">撃破済み</span>}</span>
                <DeltaBar before={hpB} after={hpA} max={u.max_hp} cls="hp" />
                <span className="num small">{pctChange(hpB, hpA, u.max_hp)}</span>
              </div>
              <div className="unit-row">
                <span className="unit-name muted">
                  {(u.weaknesses ?? []).map((w) => <ElementBadge key={w} element={w} />)}
                </span>
                <DeltaBar before={tB} after={tA} max={u.max_toughness ?? 1} cls="tough" />
                <span className="num small">{fmtChange(tB, tA)}/{u.max_toughness}</span>
              </div>
            </div>
          );
        })}
      </section>

      <section className="insp-sec">
        <h4>行動値テーブル（次に動く順・行動前→行動後）</h4>
        <table className="kv av-table">
          <thead><tr><th>#</th><th>ユニット</th><th>残りAV</th><th>速度</th></tr></thead>
          <tbody>
            {avTable.map((u, i) => (
              <tr key={u.name} className={u.side}>
                <td>{i + 1}</td>
                <td><span className="av-unit"><UnitIcon name={u.name} size={18} color={colorOf(u.name)} enemy={u.side !== "ally"} />{unitName(u.name)}</span></td>
                <td className="num">{fmtChange(beforeOf(u)?.av_remaining ?? u.av_remaining, u.av_remaining, 2)}</td><td className="num">{fmt(u.spd, 1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="insp-sec">
        <h4>バフ / デバフ</h4>
        {[...after.allies, ...after.enemies].map((u) => (
          <details key={u.name} className="buff-block" open={!closedBuffUnits.has(u.name)}
            onToggle={(e) => { if (e.currentTarget.open) closedBuffUnits.delete(u.name); else closedBuffUnits.add(u.name); }}>
            <summary className="buff-unit"><UnitIcon name={u.name} size={16} color={colorOf(u.name)} enemy={u.side !== "ally"} />{unitName(u.name)}
              <span className="muted small">{u.buffs.length ? ` ${u.buffs.length}` : ""}</span></summary>
            <BuffTable u={u} />
          </details>
        ))}
      </section>
    </>
  );
}

export function Inspector() {
  const selected = useStore((s) => s.selected);
  if (selected?.kind === "party") return <div className="inspector" id={PARTY_INSPECTOR_ID} />;
  return <RunInspector />;
}

function RunInspector() {
  const selected = useStore((s) => s.selected);
  const run = useStore((s) => (selected?.kind === "run" ? s.runCache[selected.id] : undefined));
  const routeIndex = useStore((s) => s.routeIndex);
  const entryIndex = useStore((s) => s.entryIndex);
  const setEntry = useStore((s) => s.setEntry);
  const route = run?.result?.routes[routeIndex];
  const allies = route?.units.allies ?? [];
  const cols = allyColors(runAllyElements(allies, run?.snapshot?.party?.records));
  const allyColor = new Map(allies.map((n, i) => [n, cols[i]]));

  // ← → で前後のステップへ
  useEffect(() => {
    if (!route) return;
    const acts = route.timeline.filter((e) => e.actor).map((e) => e.index);
    const onKey = (ev: KeyboardEvent) => {
      if ((ev.target as HTMLElement)?.tagName === "INPUT") return;
      if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
      const pos = entryIndex === null ? -1 : acts.indexOf(entryIndex);
      const next = ev.key === "ArrowRight" ? acts[Math.min(acts.length - 1, pos + 1)] : acts[Math.max(0, pos - 1)];
      if (next !== undefined) setEntry(next);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [route, entryIndex, setEntry]);

  if (!route) {
    return <div className="inspector empty-insp">求解結果を選び、タイムライン上の行動をクリックすると、ここに詳細が出ます。</div>;
  }
  const entry = entryIndex !== null ? route.timeline[entryIndex] : null;
  return (
    <div className="inspector">
      {entry ? <EntryDetail e={entry} enemyNames={new Set(route.units.enemies.flat())} allyColor={allyColor} />
        : <div className="empty-insp">タイムラインの行動（マーカー）をクリックしてください。← → キーで前後に移動できます。</div>}
    </div>
  );
}
