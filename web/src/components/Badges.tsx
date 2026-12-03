import { deltaSegments, spDeltaLabel } from "../util";
import { ElementIcon } from "./Icons";

/** 属性。アイコン画像が取れれば画像、取れなければ色付きの1文字 */
export function ElementBadge({ element, size }: { element: string; size?: number }) {
  return <ElementIcon element={element} size={size} />;
}

export function SpBadge({ delta }: { delta: number | string }) {
  const { text, cls } = spDeltaLabel(delta);
  return <span className={`badge sp ${cls}`} title="SP の増減">SP{text}</span>;
}

export function StatusDot({ status }: { status: string }) {
  return <span className={`dot dot-${status}`} />;
}

export function Bar({ value, max, cls }: { value: number; max: number; cls: string }) {
  const r = max > 0 ? Math.max(0, Math.min(1, value / max)) : 0;
  return (
    <span className={`bar ${cls}`}>
      <span className="bar-fill" style={{ width: `${r * 100}%` }} />
    </span>
  );
}

/** 行動前→行動後のバー。共通部分は通常色、増えた分は黄、減った分は薄い赤 */
export function DeltaBar({ before, after, max, cls }: { before: number; after: number; max: number; cls: string }) {
  const { base, up, down } = deltaSegments(before, after, max);
  return (
    <span className={`bar ${cls}`}>
      <span className="bar-fill" style={{ width: `${base * 100}%` }} />
      {up > 0 && <span className="bar-seg seg-up" style={{ left: `${base * 100}%`, width: `${up * 100}%` }} />}
      {down > 0 && <span className="bar-seg seg-down" style={{ left: `${base * 100}%`, width: `${down * 100}%` }} />}
    </span>
  );
}
