import { useEffect, useState } from "react";
import { api } from "../api";
import { ElementBadge } from "../components/Badges";
import { Info, UnitIcon } from "../components/Icons";
import { newId, useStore } from "../store";
import type { CharacterView, Loadout, ProfileDetail } from "../types";
import { fmt, pct } from "../util";

const PROVIDER_LABEL: Record<string, string> = { enka: "Enka.Network", mihomo: "Mihomo" };

const STATS: { key: string; label: string; pct?: boolean }[] = [
  { key: "hp", label: "HP" }, { key: "atk", label: "攻撃力" }, { key: "def", label: "防御力" },
  { key: "spd", label: "速度" }, { key: "crit_rate", label: "会心率", pct: true },
  { key: "crit_dmg", label: "会心ダメ", pct: true }, { key: "break_effect", label: "撃破特効", pct: true },
  { key: "energy_regen", label: "EP回復効率", pct: true }, { key: "effect_hit", label: "効果命中", pct: true },
];

function localTime(iso: string) {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString("ja-JP", { hour12: false });
}

function CharacterCard({ c, checked, disabled, onToggle }: {
  c: CharacterView; checked: boolean; disabled: boolean; onToggle: () => void;
}) {
  const ref = c.reference_stats;
  return (
    <div className={`card member import-card ${checked ? "picked" : ""} ${c.error ? "unusable" : ""}`}>
      <div className="member-head">
        <input type="checkbox" checked={checked} disabled={disabled || !!c.error} onChange={onToggle}
          title={c.error ? "このキャラはエンジンで組み立てられません" : "パーティに入れる"} />
        <UnitIcon name={String(c.avatar_id)} size={36} title={c.name ?? String(c.avatar_id)} />
        {c.element && <ElementBadge element={c.element} />}
        <b>{c.name ?? c.avatar_id}</b>
        <span className="muted">E{c.eidolon} Lv{c.level}{c.assist ? " / サポート枠" : ""}</span>
        <span className="spacer" />
        <span className={`pill ${c.kit ? "pill-ok" : "pill-warn"}`}>{c.error ? "使用不可" : c.kit ? "キット実装済み" : "代役"}</span>
      </div>
      <div className="import-sub">
        <span>{c.light_cone ? `${c.light_cone.name ?? "光円錐"}（重畳${c.light_cone.superimpose}）` : "光円錐なし"}</span>
        <span className="muted">{c.relic_sets.map((s) => `${s.set_name ?? s.set_id}×${s.pieces}`).join(" / ") || "遺物なし"}</span>
      </div>
      {c.error ? <div className="error-box small">{c.error}</div> : c.stats && (
        <table className="stat-table compact">
          <thead><tr><th>ステータス</th><th>エンジン</th>{ref && <th>ゲーム内</th>}</tr></thead>
          <tbody>
            {STATS.map((s) => {
              const v = c.stats![s.key];
              const r = ref?.[s.key];
              const off = r !== undefined && r !== 0 && Math.abs(v - r) / Math.abs(r) > 0.005;
              return (
                <tr key={s.key}>
                  <td>{s.label}</td>
                  <td className={`num ${off ? "warn" : ""}`}>{s.pct ? pct(v) : fmt(v, s.key === "spd" ? 2 : 0)}</td>
                  {ref && <td className="num muted">{r === undefined ? "―" : s.pct ? pct(r) : fmt(r, s.key === "spd" ? 2 : 0)}</td>}
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {c.missing.length > 0 && (
        <ul className="notes small">{c.missing.map((m) => <li key={m} className="warn">{m}</li>)}</ul>
      )}
    </div>
  );
}

export function ImportView() {
  const ws = useStore((s) => s.workspace)!;
  const profiles = useStore((s) => s.profiles);
  const refreshProfiles = useStore((s) => s.refreshProfiles);
  const edit = useStore((s) => s.edit);
  const select = useStore((s) => s.select);
  const log = useStore((s) => s.log);
  const [uid, setUid] = useState("");
  // 旧版がブラウザに残した UID を消す（今の版は UID をブラウザに保存しない）
  useEffect(() => { localStorage.removeItem("hsrgui.lastUid"); }, []);
  const [source, setSource] = useState<"enka" | "mihomo">("enka");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [current, setCurrent] = useState<ProfileDetail | null>(null);
  const [picked, setPicked] = useState<number[]>([]);
  const [target, setTarget] = useState<string>("new");

  const open = async (id: string) => {
    try {
      setCurrent(await api.getProfile(id));
      setPicked([]);
    } catch (e) { log("ERROR", `取り込みデータを開けません: ${(e as Error).message}`); }
  };

  useEffect(() => {
    if (!current && profiles[0]) void open(profiles[0].id);
  }, [profiles.length]);

  const doFetch = async () => {
    const u = uid.trim();
    if (!/^\d{6,12}$/.test(u)) { setErr("UID は 6〜12 桁の数字で入力してください"); return; }
    setBusy(true); setErr(null);
    log("INFO", `${PROVIDER_LABEL[source]} からプロフィールを取得しています…`);
    try {
      const p = await api.fetchProfile(u, source);
      setCurrent(p); setPicked([]);
      await refreshProfiles();
      log("INFO", `取得しました（${p.characters.length} キャラ）${p.cached ? " ※60秒以内の再取得のため前回の結果を表示" : ""}`);
    } catch (e) {
      const msg = (e as Error).message;
      setErr(msg);
      log("ERROR", `取得に失敗しました: ${msg}`);
    } finally { setBusy(false); }
  };

  const toggle = (id: number) =>
    setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : p.length >= 4 ? p : [...p, id]));

  const addToParty = async () => {
    if (!current || !picked.length) return;
    const names = picked.map((id) => current.characters.find((c) => c.avatar_id === id)?.name ?? id).join("・");
    // 装備は最後に取り込んだときの物を初期値として編成に書き込む（以後は取り込み直しても変わらない）
    let loadouts: Record<string, Loadout> = {};
    try {
      const roster = await api.getRoster(current.uid);
      loadouts = Object.fromEntries(roster.characters.filter((c) => picked.includes(c.avatar_id))
        .map((c) => [String(c.avatar_id), c.loadout]));
    } catch (e) { setErr((e as Error).message); return; }
    const fields = { source: "profile" as const, uid: current.uid, profile_id: null, members: [...picked],
      loadouts, order: [], deltas: {} };
    let partyId = target;
    edit((w) => {
      if (target === "new") {
        partyId = newId("party");
        w.problem.parties.push({ id: partyId, name: names, enka_file: null, ...fields });
      } else {
        const p = w.problem.parties.find((x) => x.id === target);
        if (!p) return;
        Object.assign(p, fields);
      }
    });
    log("INFO", `パーティに設定しました: ${names}`);
    select({ kind: "party", id: partyId });
  };

  const remove = async (id: string) => {
    if (!window.confirm("この取り込みデータを削除しますか？（このデータを使うパーティは組めなくなります。実行済みの Run は残ります）")) return;
    try {
      await api.deleteProfile(id);
      if (current?.id === id) setCurrent(null);
      await refreshProfiles();
    } catch (e) { log("ERROR", (e as Error).message); }
  };

  return (
    <div className="view">
      <div className="view-head">
        <h2>データ取り込み（UID）</h2>
        <Info>ゲーム内の「キャラ展示」に置いたキャラを取得して、パーティに使います。</Info>
      </div>

      <section className="card">
        <h3>取得 <Info>同じ UID は 60 秒以内なら前回の結果を返します。Mihomo で取ると、エンジンの計算値と
          ゲーム内の値を並べて確認できます。0.5% 以上ずれた値は黄色で示します（キットが常に掛ける効果を含むと、キャラ画面の表示とずれます）。取り込んだデータは user_data/ にだけ保存します。</Info></h3>
        <div className="form-row">
          <label>UID <input className="uid-input" value={uid} inputMode="numeric" autoComplete="off" placeholder="6〜12 桁"
            onChange={(e) => setUid(e.target.value.replace(/\D/g, ""))}
            onKeyDown={(e) => { if (e.key === "Enter") void doFetch(); }} /></label>
          <label>取得元
            <select value={source} onChange={(e) => setSource(e.target.value as "enka" | "mihomo")}>
              <option value="enka">Enka.Network</option>
              <option value="mihomo">Mihomo（ゲーム内の最終ステータス付き）</option>
            </select>
          </label>
          <button className="primary" disabled={busy} onClick={() => void doFetch()}>{busy ? "取得中…" : "取得"}</button>
        </div>
        {err && <div className="error-box">{err}</div>}
      </section>

      {profiles.length > 0 && (
        <section className="card">
          <h3>取り込み済み</h3>
          <table className="cmp-table">
            <thead><tr><th>取得日時</th><th>取得元</th><th>プレイヤー</th><th>キャラ</th><th /></tr></thead>
            <tbody>
              {profiles.map((p) => (
                <tr key={p.id} className={`clickable ${current?.id === p.id ? "selected-row" : ""}`} onClick={() => void open(p.id)}>
                  <td>{localTime(p.fetched_at)}</td>
                  <td>{PROVIDER_LABEL[p.provider]}</td>
                  <td>{p.nickname ?? "―"}{p.level ? ` / Lv${p.level}` : ""}{p.label ? `（${p.label}）` : ""}</td>
                  <td className="muted">{p.characters.map((c) => c.name ?? c.avatar_id).join("、")}</td>
                  <td><button className="icon-btn" title="削除" onClick={(e) => { e.stopPropagation(); void remove(p.id); }}>×</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {current && (
        <>
          <section className="card sticky-actions">
            <div className="form-row">
              <b>{current.nickname ?? "プレイヤー"}</b>
              <span className="muted">{PROVIDER_LABEL[current.provider]} / {localTime(current.fetched_at)}</span>
              <span className="spacer" />
              <span>選択 {picked.length}/4（チェックした順が配置順）</span>
              <select value={target} onChange={(e) => setTarget(e.target.value)}>
                <option value="new">新しいパーティを作る</option>
                {ws.problem.parties.map((p) => <option key={p.id} value={p.id}>「{p.name}」を置き換える</option>)}
              </select>
              <button className="primary" disabled={!picked.length} onClick={() => void addToParty()}>パーティへ追加</button>
            </div>
          </section>
          <section className="member-grid">
            {current.characters.map((c) => (
              <CharacterCard key={c.avatar_id} c={c} checked={picked.includes(c.avatar_id)}
                disabled={!picked.includes(c.avatar_id) && picked.length >= 4} onToggle={() => toggle(c.avatar_id)} />
            ))}
          </section>
        </>
      )}
    </div>
  );
}
