import { useState } from "react";
import { newId, sameNode, useStore } from "../store";
import type { NodeId } from "../types";
import { fmt } from "../util";
import { StatusDot } from "./Badges";

function Group({ title, onAdd, children, defaultOpen = true, extra }: {
  title: string; onAdd?: () => void; children: React.ReactNode; defaultOpen?: boolean;
  extra?: React.ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="tree-group">
      <div className="tree-group-head" onClick={() => setOpen(!open)}>
        <span className="caret">{open ? "▾" : "▸"}</span>
        <span className="tree-group-title">{title}</span>
        {extra}
        {onAdd && (
          <button className="icon-btn" title="追加" onClick={(e) => { e.stopPropagation(); onAdd(); }}>＋</button>
        )}
      </div>
      {open && <div className="tree-children">{children}</div>}
    </div>
  );
}

function Item({ node, label, sub, icon, onDuplicate, onDelete, onRename, onCtrlClick, marked, title }: {
  node: NodeId; label: string; sub?: React.ReactNode; icon?: React.ReactNode;
  onDuplicate?: () => void; onDelete?: () => void; onRename?: (name: string) => void;
  onCtrlClick?: () => void; marked?: boolean; title?: string;
}) {
  const selected = useStore((s) => s.selected);
  const select = useStore((s) => s.select);
  const [editing, setEditing] = useState(false);
  return (
    <div
      className={`tree-item ${sameNode(selected, node) ? "selected" : ""} ${marked ? "marked" : ""}`}
      title={title}
      onClick={(e) => {
        if ((e.ctrlKey || e.metaKey) && onCtrlClick) { e.preventDefault(); onCtrlClick(); return; }
        select(node);
      }}
      onDoubleClick={() => onRename && setEditing(true)}
      tabIndex={0}
    >
      {icon}
      {editing ? (
        <input
          className="rename" autoFocus defaultValue={label}
          onBlur={(e) => { onRename?.(e.target.value || label); setEditing(false); }}
          onKeyDown={(e) => {
            if (e.key === "Enter") (e.target as HTMLInputElement).blur();
            if (e.key === "Escape") setEditing(false);
          }}
        />
      ) : (
        <span className="tree-label" title={title ?? label}>{label}</span>
      )}
      {sub && <span className="tree-sub">{sub}</span>}
      <span className="tree-actions">
        {onDuplicate && <button className="icon-btn" title="複製" onClick={(e) => { e.stopPropagation(); onDuplicate(); }}>⧉</button>}
        {onDelete && <button className="icon-btn" title="削除" onClick={(e) => { e.stopPropagation(); onDelete(); }}>×</button>}
      </span>
    </div>
  );
}

export function Tree() {
  const ws = useStore((s) => s.workspace);
  const runs = useStore((s) => s.runs);
  const edit = useStore((s) => s.edit);
  const select = useStore((s) => s.select);
  const selected = useStore((s) => s.selected);
  const deleteRun = useStore((s) => s.deleteRun);
  const compareIds = useStore((s) => s.compareIds);
  const toggleCompare = useStore((s) => s.toggleCompare);
  const setCompare = useStore((s) => s.setCompare);
  const progress = useStore((s) => s.progress);
  const profiles = useStore((s) => s.profiles);
  const presets = useStore((s) => s.presets);
  if (!ws) return null;

  const onKeyDown = (e: React.KeyboardEvent) => {
    // ↑↓ で求解結果を切り替える（FR-GUI-55）
    if (selected?.kind !== "run" || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
    const i = runs.findIndex((r) => r.run_id === selected.id);
    const j = e.key === "ArrowUp" ? i - 1 : i + 1;
    if (j >= 0 && j < runs.length) { e.preventDefault(); select({ kind: "run", id: runs[j].run_id }); }
  };

  return (
    <div className="tree" onKeyDown={onKeyDown}>
      <Group title="手持ちデータ">
        <Item node={{ kind: "import" }} label="データ取り込み（UID）" icon={<span className="ico">↓</span>}
          sub={profiles.length ? `${profiles.length}件` : undefined} />
        <Item node={{ kind: "inventory" }} label="所持遺物" icon={<span className="ico">◇</span>} />
      </Group>
      <Group title="問題定義 (Problem)">
        <Group title="味方パーティ" onAdd={() => edit((w) => {
          w.problem.parties.push({ id: newId("party"), name: "新しいパーティ", source: "default",
            enka_file: null, profile_id: null, members: [], order: [], deltas: {} });
        })}>
          {ws.problem.parties.map((p) => (
            <Item key={p.id} node={{ kind: "party", id: p.id }} label={p.name}
              icon={<span className="ico">▣</span>}
              onRename={(name) => edit((w) => { w.problem.parties.find((x) => x.id === p.id)!.name = name; })}
              onDuplicate={() => edit((w) => {
                w.problem.parties.push({ ...structuredClone(p), id: newId("party"), name: `${p.name} のコピー` });
              })}
              onDelete={ws.problem.parties.length > 1 ? () => edit((w) => {
                w.problem.parties = w.problem.parties.filter((x) => x.id !== p.id);
              }) : undefined}
            />
          ))}
        </Group>
        <Group title="敵編成" onAdd={() => edit((w) => {
          w.problem.enemy_lineups.push({ id: newId("enemy"), name: "新しい敵編成", waves: [{ enemies: [{
            name: "", hp: 1000000, spd: 158, level: 80, max_toughness: 300, weaknesses: ["wind"],
            res: {}, flat_damage: 2500 }] }] });
        })}>
          {ws.problem.enemy_lineups.map((l) => (
            <Item key={l.id} node={{ kind: "enemy", id: l.id }} label={l.name}
              icon={<span className="ico">◇</span>}
              sub={`${l.waves.length}W`}
              onRename={(name) => edit((w) => { w.problem.enemy_lineups.find((x) => x.id === l.id)!.name = name; })}
              onDuplicate={() => edit((w) => {
                w.problem.enemy_lineups.push({ ...structuredClone(l), id: newId("enemy"), name: `${l.name} のコピー` });
              })}
              onDelete={ws.problem.enemy_lineups.length > 1 ? () => edit((w) => {
                w.problem.enemy_lineups = w.problem.enemy_lineups.filter((x) => x.id !== l.id);
              }) : undefined}
            />
          ))}
        </Group>
        <Item node={{ kind: "presets" }} label="敵プリセット" icon={<span className="ico">▤</span>}
          sub={presets.length ? `${presets.length}件` : undefined} />
        <Item node={{ kind: "stage" }} label="ステージ環境バフ" icon={<span className="ico">≈</span>} sub="M3" />
      </Group>

      <Group title="ソルバー設定 (Solver)" onAdd={() => edit((w) => {
        const base = w.solvers[0];
        w.solvers.push({ ...(base ? structuredClone(base) : {
          party_id: w.problem.parties[0]?.id ?? "", enemy_lineup_id: w.problem.enemy_lineups[0]?.id ?? "",
          algorithm: "beam", width: 8, max_battles: 3000, max_seconds: 60, max_depth: 200,
          max_time: 400, target_rounds: null, crit_mode: "expected", score: "av", top_k: 3, workers: null,
        }), id: newId("solver"), name: "新しいソルバー設定" });
      })}>
        {ws.solvers.map((s) => (
          <Item key={s.id} node={{ kind: "solver", id: s.id }} label={s.name}
            icon={<span className="ico">≡</span>}
            sub={`w=${s.width || "∞"}`}
            onRename={(name) => edit((w) => { w.solvers.find((x) => x.id === s.id)!.name = name; })}
            onDuplicate={() => edit((w) => {
              w.solvers.push({ ...structuredClone(s), id: newId("solver"), name: `${s.name} のコピー` });
            })}
            onDelete={ws.solvers.length > 1 ? () => edit((w) => {
              w.solvers = w.solvers.filter((x) => x.id !== s.id);
            }) : undefined}
          />
        ))}
      </Group>

      <Group title="求解結果 (Results)" extra={compareIds.length > 0 && (
        <span className="cmp-bar" onClick={(e) => e.stopPropagation()}>
          <button className="small" disabled={compareIds.length < 2} title="選んだ Run を比較"
            onClick={() => select({ kind: "compare" })}>比較 {compareIds.length}</button>
          <button className="icon-btn" title="比較の選択を解除" onClick={() => setCompare([])}>×</button>
        </span>
      )}>
        {runs.length === 0 && <div className="tree-empty">まだ実行していません</div>}
        {runs.length > 1 && compareIds.length === 0 && (
          <div className="tree-empty">Ctrl+クリックで複数選ぶと比較できます</div>
        )}
        {runs.map((r) => {
          const live = r.status === "running" && progress?.run_id === r.run_id ? progress : null;
          return (
            <Item key={r.run_id} node={{ kind: "run", id: r.run_id }}
              label={`${r.run_id}  ${r.summary.split(" / ").slice(0, 2).join(" / ")}`}
              title={r.summary}
              icon={compareIds.includes(r.run_id)
                ? <span className="cmp-no">{compareIds.indexOf(r.run_id) + 1}</span>
                : <StatusDot status={r.status} />}
              marked={compareIds.includes(r.run_id)}
              onCtrlClick={r.status !== "running" ? () => toggleCompare(r.run_id) : undefined}
              sub={<b className="av">{r.status === "running"
                ? (live ? `実行中 ${live.best_av !== null ? `${fmt(live.best_av)} AV` : `深さ${live.depth}`}` : "実行中…")
                : r.best_clear_av !== null ? `${fmt(r.best_clear_av)} AV`
                : r.status === "failed" ? "失敗" : "未撃破"}</b>}
              onDelete={r.status !== "running" ? () => void deleteRun(r.run_id) : undefined}
            />
          );
        })}
      </Group>
    </div>
  );
}
