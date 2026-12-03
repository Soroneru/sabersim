import { unitName } from "../util";
import { Info, allyColors, UnitIcon } from "../components/Icons";
import { useEffect, useState } from "react";
import { api } from "../api";
import { useStore } from "../store";
import type {
  CharacterDecisionKind, CharacterDecisions, DecisionConfig, MemberPreview, SolverConfig,
} from "../types";

/** 既定は従来の探索と同じ（行動と必殺技の順番だけを探索する） */
export const DEFAULT_DECISIONS: DecisionConfig = { ultimate_order: true, enemy_target: "rng", characters: {} };
/** 種類（"attack_target.basic" の "attack_target"）ごとの既定。action だけ探索する */
const BASE_DEFAULT: Record<string, boolean> = { action: true, ally_target: false, attack_target: false };
const baseOf = (key: string) => key.split(".")[0];
const defaultOf = (key: string) => BASE_DEFAULT[baseOf(key)] ?? false;

/** 表の列。行動の種類の選択と、どの対象を選ぶか（行動ごと）を分けて並べる */
const KIND_INFO: { key: CharacterDecisionKind; group: string; label: string; hint: string }[] = [
  { key: "action", group: "行動の種類", label: "スキル / 通常など", hint: "通常ターンにどの行動をするか" },
  { key: "attack_target.basic", group: "どの敵を狙うか", label: "通常攻撃", hint: "通常攻撃の主対象" },
  { key: "attack_target.skill", group: "どの敵を狙うか", label: "戦闘スキル", hint: "戦闘スキルの主対象（拡散なら両隣も当たる）" },
  { key: "attack_target.enhanced_basic", group: "どの敵を狙うか", label: "強化通常", hint: "強化通常攻撃の主対象" },
  { key: "ally_target.skill", group: "どの味方を選ぶか", label: "戦闘スキル", hint: "回復・バフの対象（フォフォの戦闘スキルなど）" },
  { key: "ally_target.memosprite_skill", group: "どの味方を選ぶか", label: "あたしが助ける！", hint: "ミュリオンの応援を付与する味方" },
];

function DecisionSection({ solver, onChange }: {
  solver: SolverConfig; onChange: (d: DecisionConfig) => void;
}) {
  const ws = useStore((s) => s.workspace)!;
  const party = ws.problem.parties.find((p) => p.id === solver.party_id);
  const [members, setMembers] = useState<MemberPreview[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const d = solver.decisions ?? DEFAULT_DECISIONS;

  useEffect(() => {
    if (!party) { setMembers(null); return; }
    let alive = true;
    api.previewParty(party)
      .then((p) => { if (alive) { setMembers(p.members); setErr(null); } })
      .catch((e) => { if (alive) setErr((e as Error).message); });
    return () => { alive = false; };
  }, [JSON.stringify(party)]);

  /** 行動ごとの指定 → 種類全体の指定（古い設定）→ 既定 の順に見る */
  const valueOf = (name: string, key: string): boolean => {
    const c = d.characters[name] ?? {};
    if (key in c) return c[key];
    if (baseOf(key) in c) return c[baseOf(key)];
    return defaultOf(key);
  };
  const setChar = (name: string, kinds: string[], key: string, on: boolean) => {
    // そのキャラの全列の値を行動ごとのキーで書き出し、既定と同じものは消す
    // （種類全体の古い指定もここで行動ごとに展開して消える）
    const next: CharacterDecisions = {};
    for (const k of kinds) {
      const v = k === key ? on : valueOf(name, k);
      if (v !== defaultOf(k)) next[k] = v;
    }
    const characters = { ...d.characters };
    if (Object.keys(next).length === 0) delete characters[name];
    else characters[name] = next;
    onChange({ ...d, characters });
  };
  const isDefault = d.ultimate_order && d.enemy_target === "rng" && Object.keys(d.characters).length === 0;

  return (
    <section className="card">
      <div className="card-head">
        <h3>探索する決定点</h3>
        <Info>チェックした判断だけを探索し、外した判断はキット既定で固定します（決定点として数えないので、
          深さも分岐も増えません）。探索する判断を増やすほど良い手順が見つかる可能性は上がりますが、同じビーム幅では1本あたりの余裕が減ります。
          敵が1体しかいない、対象が1人しか生きていない、など選択肢が1つのときは決定点になりません。</Info>
        <span className="spacer" />
        <button disabled={isDefault} onClick={() => onChange(DEFAULT_DECISIONS)}
          title="行動と必殺技の順番だけを探索する（従来と同じ結果）">既定に戻す</button>
      </div>
      <div className="form-grid">
        <label className="field">
          <span className="field-label">必殺技の順番 <Info>外すと、満タンになり次第キットの優先度で撃ちます。</Info></span>
          <label><input type="checkbox" checked={d.ultimate_order}
            onChange={(e) => onChange({ ...d, ultimate_order: e.target.checked })} /> 探索する</label>
        </label>
        <label className="field">
          <span className="field-label">敵の狙い <Info>挑発中は常に挑発した味方を狙います。「探索する」は運が最良だった場合の上限の目安です。</Info></span>
          <select value={d.enemy_target}
            onChange={(e) => onChange({ ...d, enemy_target: e.target.value as DecisionConfig["enemy_target"] })}>
            <option value="rng">ヘイト値の比で抽選（固定の乱数。従来どおり）</option>
            <option value="search">探索する（最も都合のよい狙い）</option>
          </select>
        </label>
      </div>
      {err && <p className="warn">{err}</p>}
      {members && (() => {
        // パーティの誰かが持つ列だけを出す
        const cols = KIND_INFO.filter((k) => members.some((m) => (m.decision_kinds ?? ["action"]).includes(k.key)));
        const groups: { group: string; span: number }[] = [];
        for (const c of cols) {
          const last = groups[groups.length - 1];
          if (last && last.group === c.group) last.span += 1;
          else groups.push({ group: c.group, span: 1 });
        }
        return (
          <table className="stat-table compact decision-table">
            <thead>
              <tr><th rowSpan={2}>キャラ</th>{groups.map((g) => <th key={g.group} colSpan={g.span}>{g.group}</th>)}</tr>
              <tr>{cols.map((k) => <th key={k.key} title={k.hint}>{k.label}</th>)}</tr>
            </thead>
            <tbody>
              {members.map((m) => {
                const kinds = m.decision_kinds ?? ["action"];
                return (
                  <tr key={m.name}>
                    <td title={m.name}><span className="av-unit"><UnitIcon name={m.name} size={22} color={allyColors(members.map((x) => x.element))[members.indexOf(m)]} />{unitName(m.name)}</span></td>
                    {cols.map((k) => {
                      if (!kinds.includes(k.key))
                        return <td key={k.key} className="muted" title="このキャラのキットには、この判断がありません">―</td>;
                      const on = valueOf(m.name, k.key);
                      return (
                        <td key={k.key}>
                          <label><input type="checkbox" checked={on}
                            onChange={(e) => setChar(m.name, kinds, k.key, e.target.checked)} /> {on ? "探索" : "固定"}</label>
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        );
      })()}
      {members && members.some((m) => m.decision_kinds === undefined) &&
        <p className="warn">キャラごとの切り替えを出すにはサーバーの再起動が必要です</p>}
    </section>
  );
}

function NumField({ label, value, onChange, step = 1, min = 0, hint, nullable }: {
  label: string; value: number | null; onChange: (v: number | null) => void;
  step?: number; min?: number; hint?: string; nullable?: boolean;
}) {
  return (
    <label className="field">
      <span className="field-label">{label}{hint && <> <Info>{hint}</Info></>}</span>
      <input type="number" className="num-input" step={step} min={min}
        value={value ?? ""} placeholder={nullable ? "なし" : undefined}
        onChange={(e) => {
          const raw = e.target.value;
          onChange(raw === "" && nullable ? null : Number(raw) || 0);
        }} />
    </label>
  );
}

export function SolverView({ solverId }: { solverId: string }) {
  const ws = useStore((s) => s.workspace)!;
  const edit = useStore((s) => s.edit);
  const startRun = useStore((s) => s.startRun);
  const runs = useStore((s) => s.runs);
  const solver = ws.solvers.find((s) => s.id === solverId);
  if (!solver) return <div className="empty">ソルバー設定が見つかりません</div>;
  const running = runs.some((r) => r.status === "running");

  const set = <K extends keyof SolverConfig>(key: K, value: SolverConfig[K]) => edit((w) => {
    w.solvers.find((s) => s.id === solverId)![key] = value;
  });

  return (
    <div className="view">
      <div className="view-head">
        <h2>{solver.name}</h2>
        <span className="spacer" />
        <button className="primary big" disabled={running} onClick={() => void startRun(solver.id)}>
          ▶ 探索実行
        </button>
      </div>

      <section className="card">
        <h3>解く問題</h3>
        <div className="form-grid">
          <label className="field">
            <span className="field-label">味方パーティ</span>
            <select value={solver.party_id} onChange={(e) => set("party_id", e.target.value)}>
              {ws.problem.parties.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>
          <label className="field">
            <span className="field-label">敵編成</span>
            <select value={solver.enemy_lineup_id} onChange={(e) => set("enemy_lineup_id", e.target.value)}>
              {ws.problem.enemy_lineups.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </select>
          </label>
          <label className="field">
            <span className="field-label">ステージ環境バフ</span>
            <select disabled><option>なし（M3 で対応）</option></select>
          </label>
        </div>
      </section>

      <section className="card">
        <h3>アルゴリズム</h3>
        <div className="form-grid">
          <label className="field">
            <span className="field-label">探索方式</span>
            <select value={solver.algorithm} onChange={() => set("algorithm", "beam")}>
              <option value="beam">Beam Search（下界による枝刈りつき）</option>
            </select>
          </label>
          <label className="field">
            <span className="field-label">スコア</span>
            <select value={solver.score} onChange={(e) => set("score", e.target.value as SolverConfig["score"])}>
              <option value="av">A: 1戦闘の撃破AV（速い）</option>
              <option value="burst">B: 0行動値の必殺技の並べ方も総当たり（精密・遅い）</option>
            </select>
          </label>
          <label className="field">
            <span className="field-label">会心の扱い</span>
            <select value={solver.crit_mode} onChange={(e) => set("crit_mode", e.target.value as SolverConfig["crit_mode"])}>
              <option value="expected">期待値</option>
              <option value="always">確定会心（会心率100%）</option>
            </select>
          </label>
        </div>
      </section>

      <section className="card">
        <h3>パラメータ <Info>探索は sabersim の plan_search.search（台本探索）をそのまま使います。
          幅で切った場合は最適性の保証がなくなり、結果画面に「打ち切り」と表示します。</Info></h3>
        <div className="form-grid">
          <NumField label="ビーム幅" value={solver.width} onChange={(v) => set("width", v ?? 0)}
            hint="0 = 無制限（枝刈りだけで閉じる。最適性の保証あり）" />
          <NumField label="戦闘回数の上限" value={solver.max_battles} step={100}
            onChange={(v) => set("max_battles", v ?? 0)} hint="探索の資源。超えたら打ち切り" />
          <NumField label="上限行動数（決定点）" value={solver.max_depth} onChange={(v) => set("max_depth", v ?? 0)} />
          <NumField label="時間上限（秒）" value={solver.max_seconds} nullable
            onChange={(v) => set("max_seconds", v)} hint="空欄なら無制限" />
          <NumField label="1戦闘の打ち切りAV" value={solver.max_time} step={10}
            onChange={(v) => set("max_time", v ?? 0)} />
          <NumField label="目標ラウンド" value={solver.target_rounds} nullable min={1}
            onChange={(v) => set("target_rounds", v)} hint="超える戦闘は不合格（第1R=150AV、以降100AV）" />
          <NumField label="表示する上位ルート数" value={solver.top_k} min={1}
            onChange={(v) => set("top_k", Math.max(1, v ?? 1))} />
          <NumField label="並列ワーカー数" value={solver.workers} nullable min={1}
            onChange={(v) => set("workers", v)} hint="空欄なら CPU 数" />
        </div>
      </section>
      <DecisionSection solver={solver} onChange={(v) => set("decisions", v)} />
    </div>
  );
}
