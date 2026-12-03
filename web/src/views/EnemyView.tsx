import { Fragment, useState } from "react";
import { api } from "../api";
import { ElementBadge } from "../components/Badges";
import { Info } from "../components/Icons";
import { useStore } from "../store";
import type { EnemyDef, EnemyLineup } from "../types";
import { ELEMENT_NAME } from "../util";

const ELEMENTS = ["physical", "fire", "ice", "lightning", "wind", "quantum", "imaginary"];

const newEnemy = (): EnemyDef => ({
  name: "", hp: 1_000_000, spd: 158, level: 80, max_toughness: 300,
  weaknesses: ["wind", "fire"], res: {}, flat_damage: 2500,
});

export function EnemyView({ lineupId }: { lineupId: string }) {
  const ws = useStore((s) => s.workspace)!;
  const edit = useStore((s) => s.edit);
  const presets = useStore((s) => s.presets);
  const refreshPresets = useStore((s) => s.refreshPresets);
  const log = useStore((s) => s.log);
  const select = useStore((s) => s.select);
  const [resOpen, setResOpen] = useState<string | null>(null);
  const lineup = ws.problem.enemy_lineups.find((l) => l.id === lineupId);
  if (!lineup) return <div className="empty">敵編成が見つかりません</div>;

  const mut = (fn: (waves: EnemyLineup["waves"]) => void) => edit((w) => {
    fn(w.problem.enemy_lineups.find((l) => l.id === lineupId)!.waves);
  });

  const num = (wi: number, ei: number, key: keyof EnemyDef) => (
    <input type="number" className="num-input"
      value={lineup.waves[wi].enemies[ei][key] as number}
      onChange={(e) => mut((waves) => {
        (waves[wi].enemies[ei] as unknown as Record<string, number>)[key] = Number(e.target.value) || 0;
      })} />
  );

  const saveAsPreset = async (e: EnemyDef, label: string) => {
    const name = window.prompt("プリセット名", e.name || label);
    if (!name) return;
    try {
      await api.createPreset({ id: "", name, category: "other", note: `${lineup.name} の ${label} から作成`,
        builtin: false, enemy: structuredClone(e) });
      await refreshPresets();
      log("INFO", `敵プリセット「${name}」を保存しました`);
    } catch (err) { log("ERROR", `敵プリセットを保存できません: ${(err as Error).message}`); }
  };

  return (
    <div className="view">
      <div className="view-head">
        <h2>{lineup.name}</h2>
        <Info>Wave ごとに敵を設定します。全 Wave を倒すと撃破です。敵の攻撃は sabersim の仕様どおり固定ダメージです（敵のダメージ式は未実装）。</Info>
      </div>
      {lineup.waves.map((wave, wi) => (
        <section className="card" key={wi}>
          <div className="card-head">
            <h3>Wave {wi + 1}</h3>
            <span className="muted">{wave.enemies.length} 体</span>
            <span className="spacer" />
            <button disabled={wave.enemies.length >= 5}
              onClick={() => mut((w) => { w[wi].enemies.push(structuredClone(w[wi].enemies.at(-1) ?? newEnemy())); })}>＋ 敵を追加</button>
            <select value="" disabled={wave.enemies.length >= 5} title="プリセットの敵をこの Wave に追加"
              onChange={(ev) => {
                const pr = presets.find((x) => x.id === ev.target.value);
                if (pr) mut((w) => { w[wi].enemies.push({ ...structuredClone(pr.enemy), name: pr.enemy.name || pr.name }); });
              }}>
              <option value="">プリセットから追加…</option>
              {presets.map((pr) => <option key={pr.id} value={pr.id}>{pr.name}</option>)}
            </select>
            <button disabled={lineup.waves.length <= 1}
              onClick={() => mut((w) => { w.splice(wi, 1); })}>Wave を削除</button>
          </div>
          <table className="enemy-table">
            <thead>
              <tr><th>#</th><th>HP</th><th>速度</th><th>Lv</th><th>靭性</th><th>弱点属性</th><th>固定ダメージ</th><th>耐性</th><th /></tr>
            </thead>
            <tbody>
              {wave.enemies.map((e, ei) => {
                const key = `${wi}-${ei}`;
                const resCount = Object.keys(e.res ?? {}).length;
                return (
                <Fragment key={ei}>
                <tr>
                  <td className="muted">W{wi + 1}E{ei + 1}</td>
                  <td>{num(wi, ei, "hp")}</td>
                  <td>{num(wi, ei, "spd")}</td>
                  <td>{num(wi, ei, "level")}</td>
                  <td>{num(wi, ei, "max_toughness")}</td>
                  <td className="weak-cell">
                    {ELEMENTS.map((el) => {
                      const on = e.weaknesses.includes(el);
                      return (
                        <button key={el} className={`weak-toggle ${on ? "on" : ""}`} title={ELEMENT_NAME[el]}
                          onClick={() => mut((w) => {
                            const list = w[wi].enemies[ei].weaknesses;
                            w[wi].enemies[ei].weaknesses = on ? list.filter((x) => x !== el) : [...list, el];
                          })}>
                          <ElementBadge element={el} />
                        </button>
                      );
                    })}
                  </td>
                  <td>{num(wi, ei, "flat_damage")}</td>
                  <td>
                    <button className="small" onClick={() => setResOpen(resOpen === key ? null : key)}>
                      {resCount ? `${resCount}件` : "既定"} {resOpen === key ? "▴" : "▾"}</button>
                  </td>
                  <td className="row-actions">
                    <button className="small" title="この敵をプリセットとして保存"
                      onClick={() => void saveAsPreset(e, `W${wi + 1}E${ei + 1}`)}>保存</button>
                    <button className="icon-btn" disabled={wave.enemies.length <= 1} title="削除"
                      onClick={() => mut((w) => { w[wi].enemies.splice(ei, 1); })}>×</button>
                  </td>
                </tr>
                {resOpen === key && (
                  <tr className="res-row">
                    <td />
                    <td colSpan={8}>
                      <span className="muted">属性耐性（%）。空欄は sabersim の既定（弱点は 0%、それ以外は 20%）</span>
                      <div className="res-grid">
                        {ELEMENTS.map((el) => (
                          <label key={el}><ElementBadge element={el} />
                            <input type="number" className="num-input" step={5}
                              value={e.res?.[el] !== undefined ? +(e.res[el] * 100).toFixed(2) : ""}
                              placeholder="既定"
                              onChange={(ev) => mut((w) => {
                                const r = { ...(w[wi].enemies[ei].res ?? {}) };
                                if (ev.target.value === "") delete r[el];
                                else r[el] = Number(ev.target.value) / 100;
                                w[wi].enemies[ei].res = r;
                              })} />
                          </label>
                        ))}
                      </div>
                    </td>
                  </tr>
                )}
                </Fragment>
                );
              })}
            </tbody>
          </table>
        </section>
      ))}
      <button onClick={() => mut((w) => { w.push({ enemies: [newEnemy()] }); })}>＋ Wave を追加</button>
      <p className="hint">プリセットの管理は <button className="link" onClick={() => select({ kind: "presets" })}>敵プリセット</button> から。</p>
    </div>
  );
}
