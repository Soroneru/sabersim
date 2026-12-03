import { useRef } from "react";

/** ドラッグでパネルの幅・高さを変える区切り線。 */
export function Splitter({ dir, onDrag }: {
  dir: "col" | "row";
  onDrag: (delta: number) => void;
}) {
  const last = useRef(0);
  return (
    <div
      className={`splitter splitter-${dir}`}
      onPointerDown={(e) => {
        last.current = dir === "col" ? e.clientX : e.clientY;
        (e.target as HTMLElement).setPointerCapture(e.pointerId);
      }}
      onPointerMove={(e) => {
        if (!(e.target as HTMLElement).hasPointerCapture(e.pointerId)) return;
        const cur = dir === "col" ? e.clientX : e.clientY;
        onDrag(cur - last.current);
        last.current = cur;
      }}
    />
  );
}
