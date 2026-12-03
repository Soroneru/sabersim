// 編成画面の「概要の行」と、インスペクタに出すビルドの編集欄（光円錐・遺物・ステータス）
import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { SLOTS, SLOT_LABEL, fmtStat, statLabel } from "../equip";
import type {
  EquipmentView, InventoryRelic, LightConeChoice, LightConeEntry, MemberPreview, PartyDef, Relic,
  RelicCandidates, RelicSlot, StatDelta,
} from "../types";
import { fmt, pct, unitName } from "../util";
import { ElementBadge } from "./Badges";
import { LightConeIcon, PathIcon, RelicIcon, RelicSetIcon, UnitIcon, normPath } from "./Icons";

/** 遺物1個を短く表示する（メイン + サブ） */
export function RelicSummary({ relic, compact }: { relic: Relic; compact?: boolean }) {
  return (
    <div className={`relic-summary ${compact ? "compact" : ""}`}>
      <div className="relic-main">
        <b>{statLabel(relic.main_stat.property)}</b> {fmtStat(relic.main_stat.property, relic.main_stat.value)}
        <span className="muted"> +{relic.level}</span>
      </div>
      <div className="relic-subs">
        {relic.substats.map((s) => (
          <span key={s.property} className="relic-sub">
            {statLabel(s.property)} {fmtStat(s.property, s.value)}
            {s.count ? <span className="muted">（{s.count}）</span> : null}
          </span>
        ))}
      </div>
    </div>
  );
}

/** インスペクタの表示内容 */
export type BuildMode = { kind: "build" } | { kind: "relic"; slot: RelicSlot } | { kind: "lc" };

const epRate = (m: MemberPreview) => 1 + (m.stats.energy_regen ?? 0);

/** 光円錐のバッジ。Lv80・重畳1 のときは出さない */
export function lcBadge(lc: EquipmentView["light_cone"]): string {
  if (!lc) return "";
  return [lc.level < 80 ? `Lv${lc.level}` : "", lc.superimpose > 1 ? `重畳${lc.superimpose}` : ""]
    .filter(Boolean).join("・");
}

function SetChip({ s }: { s: EquipmentView["relic_sets"][number] }) {
  const unimpl = s.implemented_pieces == null;
  const c = s.condition;
  const head = `${s.set_name ?? s.set_id} ×${s.pieces}\n`;
  const title = head + (unimpl ? "セット効果が未実装（ステータスの上乗せだけ反映）"
    : c ? `${c.label}: ${c.met ? "満たしている" : "満たしていない"}`
      : s.active ? "セット効果が発動中" : `${s.implemented_pieces}セットで発動`);
  return (
    <span className={`set-chip ${s.active ? "on" : ""}`} title={title}>
      <RelicSetIcon setId={s.set_id} size={15} />
      <span className="set-chip-name">{s.set_name ?? s.set_id}</span> ×{s.pieces}
      {unimpl && <span className="muted">（未実装）</span>}
      {c && <span className={c.met ? "cond ok" : "cond ng"}>{c.met ? "✓" : "✗"}</span>}
    </span>
  );
}

function Diff({ now, before, digits = 1, invert = false, suffix = "" }: {
  now: number | null | undefined; before: number | null | undefined; digits?: number; invert?: boolean; suffix?: string;
}) {
  if (now == null || before == null) return null;
  const d = now - before;
  if (Math.abs(d) < 10 ** -digits / 2) return null;
  const good = invert ? d < 0 : d > 0;
  return <small className={good ? "up" : "down"}>{d > 0 ? "+" : "−"}{Math.abs(d).toFixed(digits)}{suffix}</small>;
}

export function OverviewHeader() {
  return (
    <div className="ov-head">
      <span /><span /><span>キャラ</span><span>光円錐</span><span>遺物</span><span>セット効果</span>
      <span className="r">速度</span><span className="r" title="戦闘開始の処理（ウェンワーク・秘技など）を済ませた後、最初に行動するまでの行動値">初期AV</span>
      <span className="r">EP回復効率</span>
    </div>
  );
}

/** 概要の1行: どういう編成かを一目で見るための情報だけ */
export function OverviewRow({ m, index, color, base, focused, mode, onFocus }: {
  m: MemberPreview; index: number; color: string; base: MemberPreview | undefined;
  focused: boolean; mode: BuildMode; onFocus: (mode: BuildMode) => void;
}) {
  const eq = m.equipment;
  const lc = eq?.light_cone ?? null;
  const badge = lcBadge(lc);
  const dupSlots = Object.keys(eq?.duplicates ?? {}) as RelicSlot[];
  const pick = (e: React.MouseEvent, md: BuildMode) => { e.stopPropagation(); onFocus(md); };
  return (
    <div className={`ov-row ${focused ? "sel" : ""}`} onClick={() => onFocus({ kind: "build" })}>
      <b className="ov-order">{index + 1}</b>
      <UnitIcon name={m.name} size={38} color={color} />
      <div className="ov-name">
        <b title={m.name}>{unitName(m.name)}</b>
        <div className="ov-badges">
          <ElementBadge element={m.element} size={15} />
          {m.path && <PathIcon path={m.path} size={15} />}
          <span className="mini-badge">E{m.eidolon}</span>
        </div>
        <div className="flags">
          {dupSlots.length > 0 && <span className="flag w" title={`${dupSlots.map((s) => SLOT_LABEL[s]).join("・")}の遺物をほかのキャラも着けています`}>重複装備</span>}
          {m.kit === null && <span className="flag w" title="キットが未実装のため代役で動きます">代役</span>}
          {lc && !lc.implemented && <span className="flag" title="光円錐の効果は未実装（基礎値だけ反映）">光円錐効果なし</span>}
        </div>
      </div>
      <div className={`ov-lc ${focused && mode.kind === "lc" ? "sel" : ""}`}
        onClick={eq ? (e) => pick(e, { kind: "lc" }) : undefined}
        title={lc ? `${lc.name ?? lc.tid}（Lv${lc.level}・重畳${lc.superimpose}）` : ""}>
        {lc ? <LightConeIcon tid={lc.tid} size={42} /> : eq ? <span className="ov-empty">なし</span> : null}
        {badge && <span className="ov-lc-badge">{badge}</span>}
      </div>
      <div className="ov-relics">
        {eq && SLOTS.map((slot) => {
          const r = eq.relics[slot];
          const sel = focused && mode.kind === "relic" && mode.slot === slot;
          const title = r ? `${SLOT_LABEL[slot]}：${statLabel(r.main_stat.property)} ${fmtStat(r.main_stat.property, r.main_stat.value)}・${r.set_name ?? r.set_id}`
            : `${SLOT_LABEL[slot]}：なし`;
          return (
            <div key={slot} className={`ov-relic ${sel ? "sel" : ""} ${dupSlots.includes(slot) ? "dup" : ""}`}
              onClick={(e) => pick(e, { kind: "relic", slot })} title={title}>
              {r ? <RelicIcon setId={r.set_id} slot={slot} size={32} /> : <span className="ov-empty">{SLOT_LABEL[slot]}</span>}
            </div>
          );
        })}
      </div>
      <div className="ov-sets">{eq?.relic_sets.map((s) => <SetChip key={s.set_id} s={s} />)}</div>
      <div className="ov-v"><b>{fmt(m.stats.spd, 1)}</b><Diff now={m.stats.spd} before={base?.stats.spd} /></div>
      <div className="ov-v"><b>{m.initial_av == null ? "―" : fmt(m.initial_av, 1)}</b>
        <Diff now={m.initial_av} before={base?.initial_av} invert /></div>
      <div className="ov-v"><b>{pct(epRate(m))}</b>
        {base && <Diff now={epRate(m) * 100} before={epRate(base) * 100} suffix="%" />}</div>
    </div>
  );
}

const STAT_ROWS: { key: string; label: string; pct?: boolean; delta?: keyof StatDelta }[] = [
  { key: "hp", label: "HP" }, { key: "atk", label: "攻撃力" }, { key: "def", label: "防御力" },
  { key: "spd", label: "速度", delta: "spd_flat" },
  { key: "crit_rate", label: "会心率", pct: true, delta: "crit_rate" },
  { key: "crit_dmg", label: "会心ダメ", pct: true, delta: "crit_dmg" },
  { key: "break_effect", label: "撃破特効", pct: true, delta: "break_effect" },
  { key: "energy_regen", label: "EP回復効率", pct: true, delta: "energy_regen" },
  { key: "effect_hit", label: "効果命中", pct: true, delta: "effect_hit" },
];

export interface BuildActions {
  move: (d: number) => void;
  setDelta: (key: keyof StatDelta, value: number) => void;
  resetDelta: () => void;
  setTechnique: (on: boolean) => void;
  setLightCone: (c: LightConeChoice) => void;
  setRelic: (slot: RelicSlot, id: string | null) => void;
  /** 最後に取り込んだときの装備にする（null はできない: 取り込みに居ない） */
  useLastSeen: (() => void) | null;
}

/** インスペクタ: 1キャラのビルド全体 */
export function BuildInspector({ m, base, index, count, color, delta, isLastSeen, onMode, act }: {
  m: MemberPreview; base: MemberPreview | undefined; index: number; count: number; color: string;
  delta: Partial<StatDelta>; isLastSeen: boolean; onMode: (mode: BuildMode) => void; act: BuildActions;
}) {
  const eq = m.equipment;
  const lc = eq?.light_cone ?? null;
  const hasDelta = Object.values(delta).some((v) => (v ?? 0) !== 0);
  return (
    <div className="build-insp">
      <div className="bi-head">
        <UnitIcon name={m.name} size={44} color={color} />
        <div className="bi-title">
          <b title={m.name}>{unitName(m.name)} のビルド</b>
          <span className="member-badges">
            <ElementBadge element={m.element} />
            {m.path && <PathIcon path={m.path} />}
            <span className="mini-badge">E{m.eidolon}</span>
            <span className="mini-badge">Lv{m.level}</span>
            {m.kit === null && <span className="mini-badge warn">代役</span>}
          </span>
        </div>
        <span className="spacer" />
        <button className="icon-btn" disabled={index === 0} onClick={() => act.move(-1)} title="前へ">▲</button>
        <button className="icon-btn" disabled={index === count - 1} onClick={() => act.move(1)} title="後ろへ">▼</button>
      </div>

      {eq && (
        <section className="bi-sec">
          <div className="bi-sec-title">光円錐
            <span className="spacer" /><button className="link small" onClick={() => onMode({ kind: "lc" })}>変更</button></div>
          <div className="bi-lc" onClick={() => onMode({ kind: "lc" })}>
            {lc ? <LightConeIcon tid={lc.tid} size={42} /> : null}
            {lc ? (
              <div>
                <b>{lc.name ?? lc.tid}</b>
                <div className="member-badges">
                  <span className="mini-badge">Lv{lc.level}</span><span className="mini-badge">重畳{lc.superimpose}</span>
                  {lc.implemented ? <span className="mini-badge ok">効果あり</span> : <span className="muted small">基礎値のみ</span>}
                </div>
                {lc.base_stats && <div className="muted small">基礎 HP {Math.round(lc.base_stats.base_hp ?? 0)}・攻撃 {Math.round(lc.base_stats.base_atk ?? 0)}・防御 {Math.round(lc.base_stats.base_def ?? 0)}</div>}
              </div>
            ) : <span className="muted">なし</span>}
          </div>
        </section>
      )}

      {eq && (
        <section className="bi-sec">
          <div className="bi-sec-title">遺物<span className="spacer" /><span className="muted small">行を押すと付け替え</span></div>
          {SLOTS.map((slot) => {
            const r = eq.relics[slot];
            const dup = eq.duplicates?.[slot];
            return (
              <div key={slot} className={`bi-relic ${dup?.length ? "dup" : ""}`} onClick={() => onMode({ kind: "relic", slot })}>
                {r ? <RelicIcon setId={r.set_id} slot={slot} size={34} /> : <span className="relic-icon fallback" style={{ width: 34, height: 34 }} />}
                <div className="bi-relic-body">
                  <div className="bi-relic-head">
                    <span className="muted small">{SLOT_LABEL[slot]}</span>
                    {r ? <><b>{statLabel(r.main_stat.property)} {fmtStat(r.main_stat.property, r.main_stat.value)}</b>
                      <span className="muted small">+{r.level}・{r.set_name ?? r.set_id}</span></> : <span className="muted">なし</span>}
                  </div>
                  {r && <div className="bi-subs">{r.substats.map((s) => (
                    <span key={s.property}><span>{statLabel(s.property)}</span><span>{fmtStat(s.property, s.value)}</span></span>
                  ))}</div>}
                  {dup?.length ? <div className="warn small">{dup.map(unitName).join("・")}も装備中</div> : null}
                </div>
              </div>
            );
          })}
          <div className="set-effects">{eq.relic_sets.map((s) => <SetChip key={s.set_id} s={s} />)}</div>
          {act.useLastSeen && (isLastSeen
            ? <div className="muted small">最後に取り込んだときの装備と同じです</div>
            : <button className="link small" onClick={act.useLastSeen}
              title="遺物と光円錐を、最後に取り込んだときにこのキャラが着けていた物にする">最後に取り込んだときの装備にする</button>)}
          {eq.notes.length > 0 && <ul className="notes">{eq.notes.map((n) => <li key={n} className="warn">{n}</li>)}</ul>}
        </section>
      )}

      <section className="bi-sec">
        <div className="bi-sec-title">ステータス<span className="spacer" />
          {hasDelta && <button className="link small" onClick={act.resetDelta}>補正を元に戻す</button>}</div>
        <table className="stat-table">
          <thead><tr><th>項目</th><th>補正前</th><th>補正</th><th>補正後</th></tr></thead>
          <tbody>
            {STAT_ROWS.map((r) => {
              const now = m.stats[r.key];
              const before = base?.stats[r.key] ?? now;
              const ch = Math.abs(now - before) > 1e-9;
              const show = (v: number) => r.pct ? pct(v) : fmt(v, r.key === "spd" ? 2 : 0);
              return (
                <tr key={r.key}>
                  <td>{r.label}</td>
                  <td className="num">{show(before)}</td>
                  <td>{r.delta ? (
                    <input type="number" className="num-input" step={r.pct ? 0.1 : 1}
                      value={r.pct ? +((delta[r.delta] ?? 0) * 100).toFixed(4) : (delta[r.delta] ?? 0)}
                      onChange={(e) => { const v = Number(e.target.value) || 0; act.setDelta(r.delta!, r.pct ? v / 100 : v); }} />
                  ) : <span className="muted">―</span>}</td>
                  <td className={`num ${ch ? (now > before ? "up" : "down") : ""}`}>{show(now)}</td>
                </tr>
              );
            })}
            <tr>
              <td title="戦闘開始の処理（ウェンワーク・秘技など）を済ませた後、最初に行動するまでの行動値">初期AV</td>
              <td className="num">{fmt(base?.initial_av ?? m.initial_av, 2)}</td><td />
              <td className={`num ${base?.initial_av != null && m.initial_av != null && Math.abs(m.initial_av - base.initial_av) > 1e-6
                ? (m.initial_av < base.initial_av ? "up" : "down") : ""}`}>{fmt(m.initial_av, 2)}</td>
            </tr>
          </tbody>
        </table>
        <div className="bi-foot">
          <span>EP上限 <b>{m.max_energy}</b></span>
          <label className="technique-toggle"
            title={m.technique_available ? "戦闘に入る前に秘技を使う（戦闘開始時に効果が出る）" : "このキャラのキットは秘技を持たない（代役）"}>
            <input type="checkbox" disabled={!m.technique_available}
              checked={!!m.technique_available && !!m.use_technique}
              onChange={(e) => act.setTechnique(e.target.checked)} /> 秘技を使う
          </label>
        </div>
      </section>
    </div>
  );
}

function BackHead({ m, color, title, onBack }: { m: MemberPreview; color: string; title: string; onBack: () => void }) {
  return (
    <div className="bi-head">
      <UnitIcon name={m.name} size={36} color={color} />
      <div className="bi-title">
        <b>{unitName(m.name)} / {title}</b>
        <button className="link small" onClick={onBack}>← ビルド全体に戻る</button>
      </div>
    </div>
  );
}

// 候補の差分の並べ替え・表示に使う項目。scale は「サブステ1回分くらい」の目安で、重要度の比較に使う
const DIFF_KEYS: { key: string; label: string; pct?: boolean; scale: number }[] = [
  { key: "spd", label: "速度", scale: 2.3 },
  { key: "crit_rate", label: "会心率", pct: true, scale: 0.029 },
  { key: "crit_dmg", label: "会心ダメ", pct: true, scale: 0.058 },
  { key: "atk", label: "攻撃力", scale: 60 },
  { key: "hp", label: "HP", scale: 120 },
  { key: "def", label: "防御力", scale: 60 },
  { key: "break_effect", label: "撃破特効", pct: true, scale: 0.058 },
  { key: "energy_regen", label: "EP回復効率", pct: true, scale: 0.03 },
  { key: "effect_hit", label: "効果命中", pct: true, scale: 0.039 },
];

function signed(k: (typeof DIFF_KEYS)[number], v: number): string {
  const t = k.pct ? `${(Math.abs(v) * 100).toFixed(1)}%` : k.key === "spd" ? Math.abs(v).toFixed(1) : String(Math.round(Math.abs(v)));
  return `${v > 0 ? "+" : "−"}${t}`;
}

/** 付け替えでセット効果が切れる・揃うもの */
function setChanges(cur: EquipmentView["relic_sets"], next: { set_id: number; pieces: number }[],
  names: Map<number, string | null>): { lost: string[]; gained: string[] } {
  const lost: string[] = [], gained: string[] = [];
  const pieces = (l: { set_id: number; pieces: number }[], id: number) => l.find((x) => x.set_id === id)?.pieces ?? 0;
  const ids = new Set([...cur.map((s) => s.set_id), ...next.map((s) => s.set_id)]);
  for (const id of ids) {
    const a = pieces(cur, id), b = pieces(next, id);
    const name = names.get(id) ?? String(id);
    for (const t of [4, 2]) {
      if (a >= t && b < t) { lost.push(`${name}${t}`); break; }
      if (a < t && b >= t) { gained.push(`${name}${t}`); break; }
    }
  }
  return { lost, gained };
}

/** インスペクタ: 1部位の遺物を所持品から選ぶ */
export function RelicChooser({ m, color, slot, party, inventory, wornInParty, onBack, onPick }: {
  m: MemberPreview; color: string; slot: RelicSlot; party: PartyDef; inventory: InventoryRelic[] | null;
  wornInParty: Record<string, string[]>;
  onBack: () => void; onPick: (id: string | null) => void;
}) {
  const eq = m.equipment!;
  const cur = eq.relics[slot] ?? null;
  const [cands, setCands] = useState<RelicCandidates | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [setFilter, setSetFilter] = useState<number | "">("");
  const [mainFilter, setMainFilter] = useState("");
  const [keepSets, setKeepSets] = useState(false);
  const [sortKey, setSortKey] = useState("spd");
  const partyKey = JSON.stringify(party);

  useEffect(() => {
    let alive = true;
    setErr(null);
    const t = setTimeout(() => {
      api.relicCandidates(party, m.avatar_id!, slot)
        .then((c) => { if (alive) setCands(c); })
        .catch((e) => { if (alive) setErr((e as Error).message); });
    }, 200);
    return () => { alive = false; clearTimeout(t); };
  }, [partyKey, m.avatar_id, slot]);

  const list = useMemo(() => (inventory ?? []).filter((r) => r.slot === slot), [inventory, slot]);
  const names = useMemo(() => new Map(list.map((r) => [r.set_id, r.set_name])), [list]);
  const statsById = useMemo(() => new Map((cands?.candidates ?? []).map((c) => [c.id, c])), [cands]);
  const sets = [...names.entries()];
  const mains = [...new Set(list.map((r) => r.main_stat.property))];
  const sk = DIFF_KEYS.find((k) => k.key === sortKey) ?? DIFF_KEYS[0];
  const rows = list.map((r) => {
    const c = statsById.get(r.id);
    const diff: Record<string, number> = {};
    if (c && cands) for (const k of DIFF_KEYS) diff[k.key] = (c.stats[k.key] ?? 0) - (cands.current[k.key] ?? 0);
    const sc = c ? setChanges(eq.relic_sets, c.relic_sets, names) : { lost: [], gained: [] };
    return { r, diff, sc };
  }).filter(({ r, sc }) => (setFilter === "" || r.set_id === setFilter)
    && (!mainFilter || r.main_stat.property === mainFilter) && (!keepSets || !sc.lost.length))
    .sort((a, b) => (b.diff[sk.key] ?? 0) - (a.diff[sk.key] ?? 0));

  return (
    <div className="build-insp">
      <BackHead m={m} color={color} title={SLOT_LABEL[slot]} onBack={onBack} />
      <section className="bi-sec">
        <div className="bi-sec-title">今着けている遺物</div>
        {cur ? (
          <div className="bi-relic flat">
            <RelicIcon setId={cur.set_id} slot={slot} size={34} />
            <div className="bi-relic-body">
              <div className="bi-relic-head"><b>{statLabel(cur.main_stat.property)} {fmtStat(cur.main_stat.property, cur.main_stat.value)}</b>
                <span className="muted small">+{cur.level}・{cur.set_name ?? cur.set_id}</span></div>
              <div className="bi-subs">{cur.substats.map((s) => (
                <span key={s.property}><span>{statLabel(s.property)}</span><span>{fmtStat(s.property, s.value)}</span></span>))}</div>
            </div>
          </div>
        ) : <div className="muted">なし</div>}
        {cur && <div className="bi-actions"><button onClick={() => onPick(null)}>外す</button></div>}
      </section>
      <section className="bi-sec">
        <div className="bi-sec-title">候補（所持品の{SLOT_LABEL[slot]} {list.length}件）<span className="spacer" />
          <select className="small-select" value={sortKey} onChange={(e) => setSortKey(e.target.value)} title="並べ替え">
            {DIFF_KEYS.map((k) => <option key={k.key} value={k.key}>{k.label}が上がる順</option>)}
          </select></div>
        <div className="bi-filters">
          <select className="small-select" value={setFilter} onChange={(e) => setSetFilter(e.target.value ? Number(e.target.value) : "")}>
            <option value="">すべてのセット</option>
            {sets.map(([id, name]) => <option key={id} value={id}>{name ?? id}</option>)}
          </select>
          <select className="small-select" value={mainFilter} onChange={(e) => setMainFilter(e.target.value)}>
            <option value="">メイン: すべて</option>
            {mains.map((p) => <option key={p} value={p}>{statLabel(p)}</option>)}
          </select>
          <label className="small"><input type="checkbox" checked={keepSets} onChange={(e) => setKeepSets(e.target.checked)} /> セットを崩さない物だけ</label>
        </div>
        {err && <div className="error-box">{err}</div>}
        {inventory == null && <div className="muted">所持品を読み込み中…</div>}
        {inventory != null && list.length === 0 &&
          <div className="muted">この部位の遺物が所持品にありません。「所持遺物」画面から手入力で足せます。</div>}
        <div className="cand-list">
          {rows.map(({ r, diff, sc }) => {
            const on = cur?.id === r.id;
            const others = (wornInParty[r.id] ?? []);
            const top = DIFF_KEYS.filter((k) => Math.abs(diff[k.key] ?? 0) > (k.pct ? 0.0005 : 0.05))
              .sort((a, b) => (b.key === sk.key ? 1 : 0) - (a.key === sk.key ? 1 : 0)
                || Math.abs(diff[b.key]) / b.scale - Math.abs(diff[a.key]) / a.scale)
              .slice(0, 3);
            return (
              <div key={r.id} className={`cand ${on ? "on" : ""}`} onClick={() => !on && onPick(r.id)}
                title={on ? "装備中" : "押すと着ける"}>
                <RelicIcon setId={r.set_id} slot={slot} size={32} />
                <div className="cand-body">
                  <div><b>{statLabel(r.main_stat.property)} {fmtStat(r.main_stat.property, r.main_stat.value)}</b>
                    <span className="muted small"> {r.set_name ?? r.set_id}</span>
                    {on && <span className="mini-badge accent">装備中</span>}</div>
                  <div className="cand-subs">{r.substats.map((s) => `${statLabel(s.property)} ${fmtStat(s.property, s.value)}`).join("・")}</div>
                  <div className="small">
                    {others.length > 0 ? <span className="warn">このパーティで{others.map(unitName).join("・")}が装備中</span>
                      : <span className="muted">{r.origin === "manual" ? "手入力" : r.worn_by_name ? `最後に見たとき: ${r.worn_by_name}` : "取り込み"}</span>}
                    {sc.lost.length > 0 && <span className="warn">・{sc.lost.join("・")}セットが切れる</span>}
                    {sc.gained.length > 0 && <span className="ok">・{sc.gained.join("・")}セットになる</span>}
                  </div>
                </div>
                <div className="cand-diff">
                  {!on && top.map((k) => <div key={k.key} className={diff[k.key] > 0 ? "up" : "down"}>{k.label} {signed(k, diff[k.key])}</div>)}
                </div>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}

let lcCache: LightConeEntry[] | null = null;

/** インスペクタ: 光円錐を全カタログから選ぶ（所持品は持たない） */
export function LightConeChooser({ m, color, onBack, onPick }: {
  m: MemberPreview; color: string;
  onBack: () => void; onPick: (c: LightConeChoice) => void;
}) {
  const cur = m.equipment?.light_cone ?? null;
  const [list, setList] = useState<LightConeEntry[] | null>(lcCache);
  const [err, setErr] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [onlyImpl, setOnlyImpl] = useState(false);
  const [samePath, setSamePath] = useState(true);
  const [level, setLevel] = useState(cur?.level ?? 80);
  const [si, setSi] = useState(cur?.superimpose ?? 1);
  useEffect(() => {
    if (lcCache) return;
    api.lightConeCatalog().then((l) => { lcCache = l; setList(l); }).catch((e) => setErr((e as Error).message));
  }, []);
  useEffect(() => { setLevel(cur?.level ?? 80); setSi(cur?.superimpose ?? 1); }, [cur?.tid, cur?.level, cur?.superimpose]);
  const myPath = m.path ? normPath(m.path) : null;
  const shown = (list ?? []).filter((x) => x.has_stats && (!onlyImpl || x.implemented)
    && (!samePath || !myPath || !x.path || normPath(x.path) === myPath)
    && (!q || (x.name ?? "").includes(q) || String(x.tid).includes(q)))
    .sort((a, b) => Number(b.implemented) - Number(a.implemented) || (b.rarity ?? 0) - (a.rarity ?? 0));
  const apply = (tid: number, lv = level, s = si) => onPick({ tid, level: lv, superimpose: s });
  return (
    <div className="build-insp">
      <BackHead m={m} color={color} title="光円錐" onBack={onBack} />
      <section className="bi-sec">
        <div className="bi-sec-title">今の光円錐</div>
        {cur ? (
          <div className="bi-lc">
            <LightConeIcon tid={cur.tid} size={38} />
            <div><b>{cur.name ?? cur.tid}</b>
              <div className="bi-filters">
                <label className="small">レベル <input type="number" className="num-input" min={1} max={80} value={level}
                  onChange={(e) => { const v = Math.max(1, Math.min(80, Number(e.target.value) || 1)); setLevel(v); apply(cur.tid, v, si); }} /></label>
                <label className="small">重畳 <select className="small-select" value={si}
                  onChange={(e) => { const v = Number(e.target.value); setSi(v); apply(cur.tid, level, v); }}>
                  {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
                {cur.implemented ? <span className="mini-badge ok">効果あり</span> : <span className="muted small">基礎値のみ</span>}
              </div>
            </div>
          </div>
        ) : <div className="muted">なし</div>}
      </section>
      <section className="bi-sec">
        <div className="bi-sec-title">選ぶ<span className="spacer" /><span className="muted small">{shown.length}件</span></div>
        <div className="bi-filters">
          <input placeholder="名前で絞り込み" value={q} onChange={(e) => setQ(e.target.value)} />
          {myPath && <label className="small"><input type="checkbox" checked={samePath} onChange={(e) => setSamePath(e.target.checked)} /> 同じ運命だけ</label>}
          <label className="small"><input type="checkbox" checked={onlyImpl} onChange={(e) => setOnlyImpl(e.target.checked)} /> 効果実装済みだけ</label>
        </div>
        {err && <div className="error-box">{err}</div>}
        {!list && !err && <div className="muted">読み込み中…</div>}
        <div className="cand-list">
          {shown.map((x) => {
            const on = cur?.tid === x.tid;
            return (
              <div key={x.tid} className={`lc-item ${on ? "on" : ""}`} onClick={() => !on && apply(x.tid)} title={on ? "装備中" : "押すと着ける"}>
                <span className="rarity">{"★".repeat(x.rarity ?? 0)}</span>
                <LightConeIcon tid={x.tid} size={24} />
                <span className="lc-name">{x.name ?? x.tid}</span>
                <span className="spacer" />
                {on && <span className="mini-badge accent">装備中</span>}
                {x.implemented ? <span className="mini-badge ok">効果あり</span> : <span className="muted small">基礎値のみ</span>}
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
