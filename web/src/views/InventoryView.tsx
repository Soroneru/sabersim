import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { RelicSummary } from "../components/PartyBuild";
import { Info, RelicIcon } from "../components/Icons";
import { SetPicker } from "../components/SetPicker";
import { SLOTS, SLOT_LABEL, fmtStat, fromInput, slotAccepts, statLabel } from "../equip";
import { useStore } from "../store";
import type { InventoryRelic, RelicCatalog, RelicSlot } from "../types";

/** 所持遺物（UID ごと）の一覧・手入力・削除 */
export function InventoryView() {
  const profiles = useStore((s) => s.profiles);
  const select = useStore((s) => s.select);
  const uids = useMemo(() => [...new Set(profiles.map((p) => p.uid))], [profiles]);
  const [uid, setUid] = useState<string>(uids[0] ?? "");
  const [relics, setRelics] = useState<InventoryRelic[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [slot, setSlot] = useState<RelicSlot | "">("");
  const [origin, setOrigin] = useState<"" | "import" | "manual">("");
  const [adding, setAdding] = useState(false);

  useEffect(() => { if (!uid && uids[0]) setUid(uids[0]); }, [uids, uid]);
  const reload = () => {
    if (!uid) return;
    api.getInventory(uid).then((inv) => { setRelics(inv.relics); setErr(null); })
      .catch((e) => setErr((e as Error).message));
  };
  useEffect(reload, [uid]);

  const shown = (relics ?? []).filter((r) => (!slot || r.slot === slot) && (!origin || r.origin === origin))
    .sort((a, b) => SLOTS.indexOf(a.slot) - SLOTS.indexOf(b.slot) || a.set_id - b.set_id);

  const remove = async (r: InventoryRelic) => {
    try { await api.deleteRelic(uid, r.id); reload(); } catch (e) { setErr((e as Error).message); }
  };

  return (
    <div className="view">
      <div className="view-head">
        <h2>所持遺物</h2>
        <Info>UID を取り込むと、そのとき装備していた遺物がここに足されます。展示や装備を替えて取り込み直しても、前の遺物は残ります。中身が全く同じ遺物は1個にまとまり、強化前の物だと確実に分かる遺物だけ強化後の物に置き換わります。要らない遺物は × で消してください。</Info>
      </div>
      {uids.length === 0 ? (
        <p className="hint">まだ取り込んでいません。<button className="link" onClick={() => select({ kind: "import" })}>データ取り込み（UID）</button>から取得してください。</p>
      ) : (
        <>
          <div className="form-row">
            <label>UID <select value={uid} onChange={(e) => setUid(e.target.value)}>
              {uids.map((u) => <option key={u} value={u}>{u}</option>)}</select></label>
            <select value={slot} onChange={(e) => setSlot(e.target.value as RelicSlot | "")}>
              <option value="">すべての部位</option>
              {SLOTS.map((s) => <option key={s} value={s}>{SLOT_LABEL[s]}</option>)}
            </select>
            <select value={origin} onChange={(e) => setOrigin(e.target.value as "" | "import" | "manual")}>
              <option value="">取り込み・手入力</option>
              <option value="import">取り込みだけ</option>
              <option value="manual">手入力だけ</option>
            </select>
            <span className="muted">{shown.length} / {relics?.length ?? 0}件</span>
            <span className="spacer" />
            <button className="primary" onClick={() => setAdding((v) => !v)}>{adding ? "入力を閉じる" : "遺物を手入力で追加"}</button>
          </div>
          {err && <div className="error-box">{err}</div>}
          {adding && <ManualRelicForm uid={uid} onAdded={() => { reload(); }} />}
          <div className="inventory-grid">
            {shown.map((r) => (
              <div key={r.id} className="card inventory-item">
                <RelicIcon setId={r.set_id} slot={r.slot} size={44} title={`${SLOT_LABEL[r.slot]}・${r.set_name ?? r.set_id}`} />
                <div className="inventory-body">
                  <div className="pick-relic-head">
                    <span className="mini-badge">{SLOT_LABEL[r.slot]}</span>
                    <b className="inventory-set" title={r.set_name ?? ""}>{r.set_name ?? r.set_id}</b>
                    <span className="spacer" />
                    <button className="icon-btn" title="所持品から消す" onClick={() => void remove(r)}>×</button>
                  </div>
                  <RelicSummary relic={r} />
                  <div className="muted small">
                    {r.origin === "manual" ? "手入力" : r.worn_by_name ? `取り込み（最後に見たとき: ${r.worn_by_name}）` : "取り込み"}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

let catalogCache: RelicCatalog | null = null;

function ManualRelicForm({ uid, onAdded }: { uid: string; onAdded: () => void }) {
  const [cat, setCat] = useState<RelicCatalog | null>(catalogCache);
  const [err, setErr] = useState<string | null>(null);
  const [slot, setSlot] = useState<RelicSlot>("head");
  const [setId, setSetId] = useState<number | "">("");
  const [main, setMain] = useState("");
  const [subs, setSubs] = useState<{ property: string; value: string; count: string }[]>(
    Array.from({ length: 4 }, () => ({ property: "", value: "", count: "" })));
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    if (catalogCache) return;
    api.relicCatalog().then((c) => { catalogCache = c; setCat(c); }).catch((e) => setErr((e as Error).message));
  }, []);
  const slotInfo = cat?.slots.find((s) => s.slot === slot);
  useEffect(() => { setMain(slotInfo?.main_options[0]?.property ?? ""); }, [slot, cat]);
  const sets = (cat?.sets ?? []).filter((s) => slotAccepts(slot, s.set_id));
  useEffect(() => { if (setId !== "" && !slotAccepts(slot, setId)) setSetId(""); }, [slot]);

  const submit = async () => {
    setErr(null); setMsg(null);
    if (setId === "") { setErr("セットを選んでください"); return; }
    const sub = subs.filter((s) => s.property && s.value !== "").map((s) => ({
      property: s.property, value: fromInput(s.property, Number(s.value)),
      count: s.count ? Number(s.count) : undefined,
    }));
    try {
      await api.addRelic(uid, { set_id: setId, slot, main_property: main, substats: sub });
      setMsg("追加しました");
      setSubs(Array.from({ length: 4 }, () => ({ property: "", value: "", count: "" })));
      onAdded();
    } catch (e) { setErr((e as Error).message); }
  };

  if (!cat) return <section className="card">{err ? <div className="error-box">{err}</div> : <span className="muted">読み込み中…</span>}</section>;
  return (
    <section className="card manual-relic">
      <h3>遺物を手入力（+15）</h3>
      <div className="form-row">
        <label>部位 <select value={slot} onChange={(e) => setSlot(e.target.value as RelicSlot)}>
          {SLOTS.map((s) => <option key={s} value={s}>{SLOT_LABEL[s]}</option>)}</select></label>
        <label>セット <SetPicker value={setId} slot={slot} onChange={setSetId}
          options={sets.map((s) => ({ set_id: s.set_id, name: s.name, note: s.implemented_pieces == null ? "効果未実装" : undefined }))} /></label>
        <label>メイン <select value={main} onChange={(e) => setMain(e.target.value)}>
          {(slotInfo?.main_options ?? []).map((o) => <option key={o.property} value={o.property}>
            {statLabel(o.property)} {fmtStat(o.property, o.value)}</option>)}
        </select></label>
      </div>
      <table className="sub-input">
        <thead><tr><th>サブステータス</th><th>値（%は数字だけ）</th><th>強化回数（任意）</th></tr></thead>
        <tbody>
          {subs.map((s, i) => (
            <tr key={i}>
              <td><select value={s.property} onChange={(e) => setSubs(subs.map((x, j) => j === i ? { ...x, property: e.target.value } : x))}>
                <option value="">―</option>
                {cat.substats.filter((o) => o.property !== main).map((o) =>
                  <option key={o.property} value={o.property}>{statLabel(o.property)}</option>)}
              </select></td>
              <td><input type="number" className="num-input" step="0.1" value={s.value}
                onChange={(e) => setSubs(subs.map((x, j) => j === i ? { ...x, value: e.target.value } : x))} /></td>
              <td><input type="number" className="num-input" min={1} max={6} value={s.count}
                onChange={(e) => setSubs(subs.map((x, j) => j === i ? { ...x, count: e.target.value } : x))} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="form-row">
        <button className="primary" onClick={() => void submit()}>追加</button>
        {msg && <span className="ok">{msg}</span>}
        {err && <span className="warn">{err}</span>}
      </div>
    </section>
  );
}
