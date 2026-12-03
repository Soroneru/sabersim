import { useEffect, useRef } from "react";
import { useStore } from "../store";
import { fmt } from "../util";

export function Console() {
  const ws = useStore((s) => s.workspace);
  const selected = useStore((s) => s.selected);
  const runs = useStore((s) => s.runs);
  const progress = useStore((s) => s.progress);
  const logs = useStore((s) => s.logs);
  const filter = useStore((s) => s.logFilter);
  const setFilter = useStore((s) => s.setLogFilter);
  const clear = useStore((s) => s.clearLogs);
  const startRun = useStore((s) => s.startRun);
  const stopRun = useStore((s) => s.stopRun);
  const layout = useStore((s) => s.layout);
  const setLayout = useStore((s) => s.setLayout);
  const bodyRef = useRef<HTMLDivElement>(null);

  const running = runs.find((r) => r.status === "running");
  const solverId = selected?.kind === "solver" ? selected.id : ws?.solvers[0]?.id;
  const solver = ws?.solvers.find((s) => s.id === solverId);
  const shown = logs.filter((l) => filter === "ALL" || l.level === filter);

  useEffect(() => {
    bodyRef.current?.scrollTo({ top: bodyRef.current.scrollHeight });
  }, [shown.length]);

  return (
    <div className="console">
      <div className="console-head">
        <button className="icon-btn" onClick={() => setLayout({ bottomCollapsed: !layout.bottomCollapsed })}
          title="折りたたみ">{layout.bottomCollapsed ? "▴" : "▾"}</button>
        <b>コンソール</b>
        <button className="primary" disabled={!!running || !solver} onClick={() => solver && void startRun(solver.id)}
          title={solver ? `「${solver.name}」で探索` : ""}>▶ 探索実行{solver ? `（${solver.name}）` : ""}</button>
        <button disabled={!running} onClick={() => void stopRun()}>■ 停止</button>
        {running && progress && progress.run_id === running.run_id ? (
          <span className="progress">
            <span className="spinner" /> {running.run_id}　深さ {progress.depth}　戦闘 {progress.battles.toLocaleString()} 回
            　現在の最良 <b>{progress.best_av !== null ? `${fmt(progress.best_av)} AV` : "―"}</b>
            　残した候補 {progress.frontier}　経過 {progress.elapsed_s.toFixed(1)} 秒
          </span>
        ) : <span className="muted">{running ? "開始待ち…" : "待機中"}</span>}
        <span className="spacer" />
        <select value={filter} onChange={(e) => setFilter(e.target.value as typeof filter)}>
          <option value="ALL">すべて</option><option value="INFO">INFO</option>
          <option value="WARN">WARN</option><option value="ERROR">ERROR</option>
        </select>
        <span className="muted small">{logs.length.toLocaleString()} 行</span>
        <button onClick={() => void navigator.clipboard?.writeText(shown.map((l) => `${l.t} ${l.level} ${l.message}`).join("\n"))}
          title="表示中のログをクリップボードへ">コピー</button>
        <button onClick={clear}>クリア</button>
      </div>
      {!layout.bottomCollapsed && (
        <div className="console-body" ref={bodyRef}>
          {shown.map((l, i) => (
            <div key={i} className={`log log-${l.level}`}>
              <span className="log-t">{l.t}</span><span className="log-l">{l.level}</span><span>{l.message}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
