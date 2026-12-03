import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api";
import {
  BuildInspector, LightConeChooser, OverviewHeader, OverviewRow, RelicChooser,
  type BuildActions, type BuildMode,
} from "../components/PartyBuild";
import { updateLoadout } from "../equip";
import { Info, allyColors, UnitIcon } from "../components/Icons";
import { useStore } from "../store";
import type { InventoryRelic, Loadout, PartyDef, PartyPreview, ProfileSummary, Roster } from "../types";

/** 取り込んだ UID の一覧（新しい取り込み順）。ラベルは最新のニックネーム */
function uidOptions(profiles: ProfileSummary[]): { uid: string; label: string }[] {
  const latest = new Map<string, ProfileSummary>();
  for (const p of profiles) {
    const cur = latest.get(p.uid);
    if (!cur || p.fetched_at > cur.fetched_at) latest.set(p.uid, p);
  }
  return [...latest.values()].sort((a, b) => b.fetched_at.localeCompare(a.fetched_at))
    .map((p) => ({ uid: p.uid, label: `${p.nickname ?? p.uid}（UID ${p.uid}）` }));
}

const sameLoadout = (a: Loadout | undefined, b: Loadout | undefined) =>
  !!a && !!b && JSON.stringify([a.light_cone, Object.entries(a.relics ?? {}).sort()])
    === JSON.stringify([b.light_cone, Object.entries(b.relics ?? {}).sort()]);

/** インスペクタ欄の差し込み先（Inspector が編成画面のときに置く） */
export const PARTY_INSPECTOR_ID = "party-inspector";

export function PartyView({ partyId }: { partyId: string }) {
  const ws = useStore((s) => s.workspace)!;
  const meta = useStore((s) => s.meta);
  const edit = useStore((s) => s.edit);
  const profiles = useStore((s) => s.profiles);
  const party = ws.problem.parties.find((p) => p.id === partyId);
  const [preview, setPreview] = useState<PartyPreview | null>(null);
  const [base, setBase] = useState<PartyPreview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [inventory, setInventory] = useState<InventoryRelic[] | null>(null);
  const [showMembers, setShowMembers] = useState(false);
  const [showNotes, setShowNotes] = useState(false);
  const [focus, setFocus] = useState<{ name: string | null; mode: BuildMode }>({ name: null, mode: { kind: "build" } });
  const [inspEl, setInspEl] = useState<HTMLElement | null>(null);
  const [roster, setRoster] = useState<Roster | null>(null);
  const uid = party?.source === "profile"
    ? party.uid ?? profiles.find((p) => p.id === party.profile_id)?.uid ?? null : null;
  const uids = uidOptions(profiles);

  // 手持ちのキャラ（キャラごとに最新の取り込み）と、最後に取り込んだときの装備
  useEffect(() => {
    if (!uid) { setRoster(null); return; }
    let alive = true;
    api.getRoster(uid).then((r) => { if (alive) setRoster(r); })
      .catch((e) => { if (alive) setErr((e as Error).message); });
    return () => { alive = false; };
  }, [uid, profiles]);
  const lastSeen = (aid: number) => roster?.characters.find((c) => c.avatar_id === aid)?.loadout;

  // インスペクタ欄（右のペイン）にビルドの編集を出す
  useEffect(() => { setInspEl(document.getElementById(PARTY_INSPECTOR_ID)); });

  // 遺物の所持品（UID ごと）。付け替えの候補に使う
  useEffect(() => {
    if (!uid) { setInventory(null); return; }
    let alive = true;
    api.getInventory(uid).then((inv) => { if (alive) setInventory(inv.relics); })
      .catch((e) => { if (alive) setErr((e as Error).message); });
    return () => { alive = false; };
  }, [uid, profiles]);

  // 即時反映: 編集のたびに再計算（300ms デバウンス）。base は補正なし
  useEffect(() => {
    if (!party) return;
    const t = setTimeout(async () => {
      try {
        const [p, b] = await Promise.all([
          api.previewParty(party),
          api.previewParty({ ...party, deltas: {} }),
        ]);
        setPreview(p); setBase(b); setErr(null);
      } catch (e) { setErr((e as Error).message); }
    }, 300);
    return () => clearTimeout(t);
  }, [JSON.stringify(party)]);

  if (!party) return <div className="empty">パーティが見つかりません</div>;
  const members = preview?.members ?? [];
  const colors = allyColors(members.map((m) => m.element));
  const names = members.map((m) => m.name);
  const focusIdx = Math.max(0, names.indexOf(focus.name ?? ""));
  const fm = members[focusIdx];
  const mode: BuildMode = fm && (fm.name === focus.name || focus.name === null) ? focus.mode : { kind: "build" };
  const setMode = (name: string, md: BuildMode) => setFocus({ name, mode: md });

  const mutate = (f: (p: PartyDef) => void) => edit((w) => { f(w.problem.parties.find((x) => x.id === partyId)!); });

  /** UID を選ぶ（読み込み元を UID に切り替えるときも）。手持ちに居るメンバーは装備ごと残す */
  const chooseUid = async (next: string | null) => {
    let r: Roster | null = null;
    if (next) {
      try { r = await api.getRoster(next); } catch (e) { setErr((e as Error).message); }
    }
    mutate((p) => {
      const sameUid = p.source === "profile" && (p.uid ?? null) === next;
      p.source = "profile"; p.uid = next; p.profile_id = null;
      const has = (aid: number) => !!r?.characters.some((c) => c.avatar_id === aid);
      let members = (p.members ?? []).filter(has);
      if (!members.length) members = (r?.characters ?? []).slice(0, 4).map((c) => c.avatar_id);
      const lo: Record<string, Loadout> = {};
      for (const aid of members) {
        const key = String(aid);
        const keep = sameUid ? p.loadouts?.[key] : undefined;
        const seen = r?.characters.find((c) => c.avatar_id === aid)?.loadout;
        if (keep ?? seen) lo[key] = structuredClone((keep ?? seen)!);
      }
      p.members = members; p.loadouts = lo;
      if (!sameUid) { p.order = []; p.deltas = {}; }
    });
  };

  // 遺物 ID -> このパーティで着けているキャラ名
  const wornBy: Record<string, string[]> = {};
  for (const m of members) {
    for (const r of Object.values(m.equipment?.relics ?? {})) if (r) (wornBy[r.id] ??= []).push(m.name);
  }

  const actionsFor = (name: string, avatarId: number | undefined, i: number): BuildActions => {
    const lo = (f: Parameters<typeof updateLoadout>[2]) => {
      if (avatarId != null) mutate((p) => updateLoadout(p, avatarId, f));
    };
    const seen = avatarId != null ? lastSeen(avatarId) : undefined;
    return {
      move: (d) => mutate((p) => {
        const order = [...names];
        const j = i + d;
        if (j < 0 || j >= order.length) return;
        [order[i], order[j]] = [order[j], order[i]];
        p.order = order;
      }),
      setDelta: (key, value) => mutate((p) => { p.deltas[name] = { ...(p.deltas[name] ?? {}), [key]: value }; }),
      resetDelta: () => mutate((p) => { delete p.deltas[name]; }),
      setTechnique: (on) => mutate((p) => { p.techniques = { ...(p.techniques ?? {}), [name]: on }; }),
      setLightCone: (c) => lo((l) => { l.light_cone = c; }),
      setRelic: (slot, id) => lo((l) => { l.relics = { ...(l.relics ?? {}), [slot]: id }; }),
      useLastSeen: seen ? () => mutate((p) => {
        p.loadouts = { ...(p.loadouts ?? {}), [String(avatarId)]: structuredClone(seen) };
      }) : null,
    };
  };

  const stand = members.filter((m) => m.kit === null).length;
  const lcOff = members.filter((m) => m.equipment?.light_cone && !m.equipment.light_cone.implemented).length;
  const implSummary = party.source !== "profile"
    ? { ok: true, text: "キットの状況" }
    : stand || lcOff
      ? { ok: false, text: [stand ? `${stand}人が代役（キット未実装）` : "", lcOff ? `${lcOff}人の光円錐の効果が未実装` : ""].filter(Boolean).join("・") }
      : { ok: true, text: `✓ ${members.length}人ともキット・光円錐の効果が実装済み` };

  let inspector: React.ReactNode = <div className="empty-insp">行を押すと、そのキャラのビルドがここに出ます。</div>;
  if (fm) {
    const fb = base?.members.find((x) => x.name === fm.name);
    const act = actionsFor(fm.name, fm.avatar_id, focusIdx);
    const others: Record<string, string[]> = {};
    for (const [id, ns] of Object.entries(wornBy)) {
      const rest = ns.filter((n) => n !== fm.name);
      if (rest.length) others[id] = rest;
    }
    const back = () => setMode(fm.name, { kind: "build" });
    if (mode.kind === "relic" && fm.equipment && fm.avatar_id != null) {
      inspector = <RelicChooser key={`${fm.name}-${mode.slot}`} m={fm} color={colors[focusIdx]} slot={mode.slot} party={party}
        inventory={inventory} wornInParty={others}
        onBack={back} onPick={(id) => act.setRelic(mode.slot, id)} />;
    } else if (mode.kind === "lc" && fm.equipment) {
      inspector = <LightConeChooser key={fm.name} m={fm} color={colors[focusIdx]}
        onBack={back} onPick={act.setLightCone} />;
    } else {
      inspector = <BuildInspector m={fm} base={fb} index={focusIdx} count={members.length} color={colors[focusIdx]}
        delta={party.deltas[fm.name] ?? {}}
        isLastSeen={fm.avatar_id != null && sameLoadout(party.loadouts?.[String(fm.avatar_id)], lastSeen(fm.avatar_id))}
        onMode={(md) => setMode(fm.name, md)} act={act} />;
    }
  }

  return (
    <div className="view">
      <div className="view-head">
        <h2>{party.name}</h2>
        <span className="party-faces">{members.map((m, i) => <UnitIcon key={m.name} name={m.name} size={26} color={colors[i]} />)}</span>
        <Info>味方パーティは最大4名です。配置順は被弾率に影響します。行を押すと右のインスペクタでビルドを編集できます。</Info>
      </div>

      <div className="party-bar">
        {party.source === "profile" ? (
          <>
            {uids.length > 1 || !uids.some((u) => u.uid === uid) ? (
              <select value={uid ?? ""} onChange={(e) => void chooseUid(e.target.value)} title="使う UID">
                {!uids.some((u) => u.uid === uid) && <option value={uid ?? ""}>（見つかりません）</option>}
                {uids.map((u) => <option key={u.uid} value={u.uid}>{u.label}</option>)}
              </select>
            ) : <span className="muted small">{uids.find((u) => u.uid === uid)?.label}</span>}
            <button className="link" onClick={() => setShowMembers(!showMembers)}>
              {showMembers ? "メンバー選びを閉じる" : "メンバーを変える"}</button>
            <Info>キャラは、この UID で取り込んだデータのうちキャラごとに一番新しいものを使います（展示から外したキャラも選べます）。
              装備は編成ごとに持ち、あとで取り込み直しても変わりません。</Info>
          </>
        ) : (
          <>
            <span className="muted small">{party.source === "enka" ? `Enka 取り込みファイル: ${party.enka_file ?? "―"}` : "既定編成（sabersim の hsr_sim）"}</span>
            {uids.length > 0 && <button className="link" onClick={() => void chooseUid(uids[0].uid)}>手持ちデータから組む</button>}
          </>
        )}
        <span className="spacer" />
        {preview?.notes.length ? (
          <button className={`link small ${implSummary.ok ? "ok" : "warn"}`} onClick={() => setShowNotes(!showNotes)}
            title="キャラごとのキットの実装状況">{implSummary.text} {showNotes ? "▴" : "▾"}</button>
        ) : null}
      </div>
      {party.source === "profile" && (() => {
        const members = party.members ?? [];
        return (
          <>
            {roster && (showMembers || members.length === 0) && (
            <div className="chip-row">
              {roster.characters.map((c) => {
                const on = members.includes(c.avatar_id);
                return (
                  <button key={c.avatar_id} className={`chip chip-face ${on ? "on" : ""}`}
                    disabled={!on && members.length >= 4}
                    title={`最後に取り込んだ日時: ${new Date(c.fetched_at).toLocaleString("ja-JP", { hour12: false })}`}
                    onClick={() => mutate((p) => {
                      const cur = p.members ?? [];
                      const key = String(c.avatar_id);
                      if (on) {
                        p.members = cur.filter((x) => x !== c.avatar_id);
                        const lo = { ...(p.loadouts ?? {}) }; delete lo[key]; p.loadouts = lo;
                      } else {
                        p.members = [...cur, c.avatar_id];
                        // 装備は最後に取り込んだときの物を初期値として書き込む（以後は編成が持つ）
                        p.loadouts = { ...(p.loadouts ?? {}), [key]: structuredClone(c.loadout) };
                      }
                      p.order = [];
                    })}>
                    <UnitIcon name={String(c.avatar_id)} size={22} title={c.name ?? String(c.avatar_id)} />
                    {on ? `${members.indexOf(c.avatar_id) + 1}. ` : ""}{c.name ?? c.avatar_id}
                  </button>
                );
              })}
            </div>
          )}
            {profiles.length === 0 && <p className="hint">まだ取り込んでいません。「データ取り込み（UID）」から取得してください。</p>}
          </>
        );
      })()}
      {showNotes && preview?.notes.length ? (
        <ul className="notes party-notes">
          {preview.notes.map((n) => (
            <li key={n.label}><b>{n.label}</b> → {n.status}
              {n.missing.length > 0 && <span className="warn">（不足: {n.missing.join(" / ")}）</span>}</li>
          ))}
        </ul>
      ) : null}

      {err && <div className="error-box">{err}</div>}
      {!!preview?.duplicate_relics && (
        <div className="warn-box">
          <b>重複装備あり</b>　同じ遺物を複数のキャラが着けています（{preview.duplicate_relics}個）。ゲームでは実現できない組み合わせです。
        </div>
      )}

      <section className="overview">
        <OverviewHeader />
        {members.map((m, i) => (
          <OverviewRow key={m.name} m={m} index={i} color={colors[i]}
            base={base?.members.find((x) => x.name === m.name)}
            focused={i === focusIdx} mode={i === focusIdx ? mode : { kind: "build" }}
            onFocus={(md) => setMode(m.name, md)} />
        ))}
        <div className="ov-legend">
          <span>初期AV＝戦闘開始の処理（ウェンワーク・秘技など）を済ませた後の値</span>
          <span>光円錐の Lv・重畳は Lv80・重畳1 以外のときだけ表示</span>
          <span>遺物はマウスを乗せるとメインステ</span>
          <span>✓／✗＝セット効果の発動条件（戦闘前のステータスで判定）</span>
        </div>
      </section>
      <details className="dev-source">
        <summary className="muted small">読み込み元を変える（開発用）</summary>
        <div className="form-row">
          <label><input type="radio" checked={party.source === "default"}
            onChange={() => edit((w) => { const p = w.problem.parties.find((x) => x.id === partyId)!;
              p.source = "default"; p.order = []; p.deltas = {}; })} /> 既定編成（sabersim の hsr_sim）</label>
          <label><input type="radio" checked={party.source === "enka"}
            onChange={() => edit((w) => { const p = w.problem.parties.find((x) => x.id === partyId)!;
              p.source = "enka"; p.enka_file = p.enka_file ?? meta?.enka_files[0] ?? null; p.order = []; p.deltas = {}; })} /> Enka 取り込みファイル</label>
          <label><input type="radio" checked={party.source === "profile"}
            onChange={() => void chooseUid(party.uid ?? uids[0]?.uid ?? null)} /> UID の取り込みデータ</label>
        </div>
        {party.source === "enka" && (
          <div className="form-row">
            <select value={party.enka_file ?? ""} onChange={(e) => edit((w) => {
              const p = w.problem.parties.find((x) => x.id === partyId)!;
              p.enka_file = e.target.value; p.order = []; p.deltas = {};
            })}>
              {(meta?.enka_files ?? []).map((f) => <option key={f} value={f}>{f}</option>)}
            </select>
            <span className="muted">sabersim の enka_import.py で取り込んだファイル</span>
          </div>
        )}
      </details>
      {inspEl && createPortal(inspector, inspEl)}
    </div>
  );
}
