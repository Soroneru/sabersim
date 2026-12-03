import { useEffect, useRef, useState } from "react";
import { curveValueAt, fmt, niceTicks, type CurvePoint } from "../util";

/** 系列の色（ダーク背景で色覚多様性の検証を通した順）。順位ではなく系列の並び順で固定して割り当てる */
const SERIES_COLORS = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"];
/** 色だけに頼らないよう、2本目以降は線種も変える */
const SERIES_DASH = ["", "7 4", "2 4", "10 3 2 3", "4 2", "", "7 4", "2 4"];

export interface CurveSeries {
  id: string;
  label: string;
  points: CurvePoint[];
  /** 線を伸ばす先の累積戦闘数（実行中は現在の戦闘数、終了後は総戦闘数） */
  end: number;
  live?: boolean;
}

const M = { top: 14, right: 64, bottom: 38, left: 58 };

export function BestCurveChart({ series, height = 260, xMin }: {
  series: CurveSeries[]; height?: number; xMin?: number;
}) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(640);
  const [hoverB, setHoverB] = useState<number | null>(null);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(Math.max(320, el.clientWidth)));
    ro.observe(el);
    setWidth(Math.max(320, el.clientWidth));
    return () => ro.disconnect();
  }, []);

  const withPts = series.filter((s) => s.points.length > 0);
  const maxEnd = Math.max(10, xMin ?? 0, ...series.map((s) => s.end),
    ...withPts.map((s) => s.points[s.points.length - 1][0]));
  const xTicks = niceTicks(0, maxEnd, Math.max(3, Math.floor(width / 110)));
  const xMax = Math.max(maxEnd, xTicks[xTicks.length - 1] ?? maxEnd);

  const avs = withPts.flatMap((s) => s.points.map((p) => p[1]));
  let yLo = avs.length ? Math.min(...avs) : 0;
  let yHi = avs.length ? Math.max(...avs) : 100;
  if (yHi - yLo < 1) { yLo -= 1; yHi += 1; }
  const pad = (yHi - yLo) * 0.06;
  yLo -= pad; yHi += pad;
  const yTicks = niceTicks(yLo, yHi, Math.max(3, Math.floor(height / 50)));

  const plotW = width - M.left - M.right;
  const plotH = height - M.top - M.bottom;
  const X = (b: number) => M.left + (b / xMax) * plotW;
  const Y = (av: number) => M.top + (1 - (av - yLo) / (yHi - yLo)) * plotH;

  const path = (s: CurveSeries) => {
    const [b0, a0] = s.points[0];
    let d = `M${X(b0)},${Y(a0)}`;
    for (const [b, av] of s.points.slice(1)) d += ` H${X(b)} V${Y(av)}`;
    return d + ` H${X(Math.max(s.end, s.points[s.points.length - 1][0]))}`;
  };

  // 末尾の値ラベルが重ならないよう、近いものは上下に離す
  const ends = withPts.map((s) => {
    const last = s.points[s.points.length - 1];
    const i = series.indexOf(s);
    return { s, i, x: X(Math.max(s.end, last[0])), y: Y(last[1]), av: last[1], ly: Y(last[1]) };
  }).sort((a, b) => a.y - b.y);
  for (let k = 1; k < ends.length; k++) {
    if (ends[k].ly - ends[k - 1].ly < 14) ends[k].ly = ends[k - 1].ly + 14;
  }

  const onMove = (e: React.MouseEvent<SVGRectElement>) => {
    const r = (e.currentTarget as SVGRectElement).getBoundingClientRect();
    const b = ((e.clientX - r.left) / r.width) * xMax;
    setHoverB(Math.max(0, Math.min(xMax, b)));
  };

  const hoverRows = hoverB === null ? [] : series.map((s, i) => ({
    s, i, v: curveValueAt(s.points, s.live ? hoverB : Math.min(hoverB, s.end)),
  }));
  const tipLeft = hoverB !== null && X(hoverB) > width - 200;

  return (
    <div className="bc-wrap" ref={wrapRef}>
      {series.length >= 2 && (
        <div className="bc-legend">
          {series.map((s, i) => (
            <span key={s.id}>
              <svg width="26" height="10"><line x1="1" x2="25" y1="5" y2="5" stroke={SERIES_COLORS[i % 8]}
                strokeWidth="2.5" strokeDasharray={SERIES_DASH[i % 8]} /></svg>
              {s.label}
            </span>
          ))}
        </div>
      )}
      <svg width={width} height={height} className="bc-svg">
        {/* 目盛りと格子 */}
        {yTicks.map((v) => (
          <g key={`y${v}`}>
            <line x1={M.left} x2={M.left + plotW} y1={Y(v)} y2={Y(v)} className="bc-grid" />
            <text x={M.left - 6} y={Y(v) + 4} className="bc-tick" textAnchor="end">{fmt(v)}</text>
          </g>
        ))}
        {xTicks.map((v) => (
          <g key={`x${v}`}>
            <line x1={X(v)} x2={X(v)} y1={M.top} y2={M.top + plotH} className="bc-grid" />
            <text x={X(v)} y={M.top + plotH + 15} className="bc-tick" textAnchor="middle">{v.toLocaleString("ja-JP")}</text>
          </g>
        ))}
        <line x1={M.left} x2={M.left + plotW} y1={M.top + plotH} y2={M.top + plotH} className="bc-axis" />
        <line x1={M.left} x2={M.left} y1={M.top} y2={M.top + plotH} className="bc-axis" />
        <text x={M.left + plotW / 2} y={height - 4} className="bc-axis-title" textAnchor="middle">累積戦闘数（戦）</text>
        <text transform={`translate(13 ${M.top + plotH / 2}) rotate(-90)`} className="bc-axis-title" textAnchor="middle">最速撃破AV</text>

        {/* 系列 */}
        {series.map((s, i) => s.points.length > 0 && (
          <path key={s.id} d={path(s)} className="bc-line" stroke={SERIES_COLORS[i % 8]}
            strokeDasharray={SERIES_DASH[i % 8]} />
        ))}
        {ends.map(({ s, i, x, y, ly, av }) => (
          <g key={`end-${s.id}`}>
            <circle cx={x} cy={y} r={4.5} fill={SERIES_COLORS[i % 8]} className="bc-end" />
            {s.live && <circle cx={x} cy={y} r={4.5} fill="none" stroke={SERIES_COLORS[i % 8]} className="bc-pulse" />}
            <text x={x + 8} y={ly + 4} className="bc-end-label">{fmt(av)}</text>
          </g>
        ))}

        {/* ホバー */}
        {hoverB !== null && (
          <g pointerEvents="none">
            <line x1={X(hoverB)} x2={X(hoverB)} y1={M.top} y2={M.top + plotH} className="bc-cross" />
            {hoverRows.map(({ s, i, v }) => v !== null && (
              <circle key={s.id} cx={X(hoverB)} cy={Y(v)} r={4} fill={SERIES_COLORS[i % 8]} className="bc-end" />
            ))}
          </g>
        )}
        <rect x={M.left} y={M.top} width={plotW} height={plotH} fill="transparent"
          onMouseMove={onMove} onMouseLeave={() => setHoverB(null)} />
      </svg>
      {hoverB !== null && (
        <div className="bc-tip" style={tipLeft ? { right: width - X(hoverB) + 10 } : { left: X(hoverB) + 10 }}>
          <div className="bc-tip-head">{Math.round(hoverB).toLocaleString("ja-JP")} 戦目まで</div>
          {hoverRows.map(({ s, i, v }) => (
            <div key={s.id} className="bc-tip-row">
              <svg width="14" height="8"><line x1="0" x2="14" y1="4" y2="4" stroke={SERIES_COLORS[i % 8]} strokeWidth="2.5"
                strokeDasharray={SERIES_DASH[i % 8]} /></svg>
              {series.length >= 2 && <span className="muted">{s.label}</span>}
              <b>{v === null ? "未撃破" : `${fmt(v)} AV`}</b>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** 推移の要約: 最速AVと、それに初めて届いた戦闘数 */
export function curveSummary(points: CurvePoint[], end: number): string {
  if (!points.length) return `まだ撃破できた戦闘がありません（${end.toLocaleString("ja-JP")} 戦）`;
  const [b, av] = points[points.length - 1];
  return `最速 ${fmt(av)} AV（${b.toLocaleString("ja-JP")} 戦目で到達 / 計 ${end.toLocaleString("ja-JP")} 戦 / 更新 ${points.length} 回）`;
}
