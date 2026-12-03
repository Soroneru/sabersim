import { useEffect, useRef, useState } from "react";
import type { RelicSlot } from "../types";
import { RelicIcon } from "./Icons";

export interface SetOption { set_id: number; name: string | null; note?: string }

/**
 * 遺物セットの選択欄。標準の <select> は画像を出せないので自前で作る。
 * アイコンは選んでいる部位の物（頭なら頭のアイコン）。名前で絞り込める。
 */
export function SetPicker({ value, options, slot, onChange, placeholder = "選んでください" }: {
  value: number | ""; options: SetOption[]; slot: RelicSlot;
  onChange: (id: number | "") => void; placeholder?: string;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("mousedown", onDown); window.removeEventListener("keydown", onKey); };
  }, [open]);
  const cur = options.find((o) => o.set_id === value);
  const shown = options.filter((o) => !q || (o.name ?? "").includes(q) || String(o.set_id).includes(q));
  const pick = (id: number | "") => { onChange(id); setOpen(false); setQ(""); };
  return (
    <div className="set-picker" ref={ref}>
      <button type="button" className="set-picker-btn" onClick={() => setOpen(!open)}>
        {cur ? <><RelicIcon setId={cur.set_id} slot={slot} size={22} /><span>{cur.name ?? cur.set_id}</span>
          {cur.note && <span className="muted small">{cur.note}</span>}</>
          : <span className="muted">{placeholder}</span>}
        <span className="spacer" /><span className="muted">▾</span>
      </button>
      {open && (
        <div className="set-picker-pop">
          <input autoFocus placeholder="名前で絞り込み" value={q} onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && shown.length) pick(shown[0].set_id); }} />
          <div className="set-picker-list">
            {shown.map((o) => (
              <div key={o.set_id} className={`set-picker-item ${o.set_id === value ? "on" : ""}`} onClick={() => pick(o.set_id)}>
                <RelicIcon setId={o.set_id} slot={slot} size={28} />
                <span className="set-picker-name">{o.name ?? o.set_id}</span>
                {o.note && <span className="muted small">{o.note}</span>}
              </div>
            ))}
            {!shown.length && <div className="muted small" style={{ padding: 6 }}>見つかりません</div>}
          </div>
        </div>
      )}
    </div>
  );
}
