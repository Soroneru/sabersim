import { useEffect } from "react";
import { Console } from "./components/Console";
import { Inspector } from "./components/Inspector";
import { Splitter } from "./components/Splitter";
import { Tree } from "./components/Tree";
import { nodeKey, sameNode, useStore } from "./store";
import type { NodeId, Workspace } from "./types";
import { CompareView } from "./views/CompareView";
import { EnemyView } from "./views/EnemyView";
import { ImportView } from "./views/ImportView";
import { InventoryView } from "./views/InventoryView";
import { PartyView } from "./views/PartyView";
import { PresetView } from "./views/PresetView";
import { RunView } from "./views/RunView";
import { SolverView } from "./views/SolverView";

function Center() {
  const selected = useStore((s) => s.selected);
  if (!selected) return <div className="empty">左のツリーから項目を選んでください</div>;
  switch (selected.kind) {
    case "party": return <PartyView key={selected.id} partyId={selected.id} />;
    case "enemy": return <EnemyView key={selected.id} lineupId={selected.id} />;
    case "solver": return <SolverView key={selected.id} solverId={selected.id} />;
    case "run": return <RunView key={selected.id} runId={selected.id} />;
    case "import": return <ImportView />;
    case "inventory": return <InventoryView />;
    case "presets": return <PresetView />;
    case "compare": return <CompareView />;
    case "stage":
      return <div className="view"><div className="view-head"><h2>ステージ環境バフ</h2></div>
        <p className="hint">記憶の乱流などの「条件 + 効果」の設定は M3 で追加します。</p></div>;
  }
}

/** タブ・パンくずの表示名。[グループ, ..., 項目名] */
export function nodePath(n: NodeId, ws: Workspace | null): string[] {
  switch (n.kind) {
    case "party": return ["問題定義", "味方パーティ", ws?.problem.parties.find((p) => p.id === n.id)?.name ?? n.id];
    case "enemy": return ["問題定義", "敵編成", ws?.problem.enemy_lineups.find((p) => p.id === n.id)?.name ?? n.id];
    case "stage": return ["問題定義", "ステージ環境バフ"];
    case "import": return ["手持ちデータ", "データ取り込み（UID）"];
    case "inventory": return ["手持ちデータ", "所持遺物"];
    case "presets": return ["問題定義", "敵プリセット"];
    case "solver": return ["ソルバー設定", ws?.solvers.find((s) => s.id === n.id)?.name ?? n.id];
    case "run": return ["求解結果", n.id];
    case "compare": return ["求解結果", "Run の比較"];
  }
}

const TAB_MARK: Record<NodeId["kind"], string> = {
  party: "P", enemy: "E", stage: "S", import: "U", inventory: "I", presets: "T", solver: "S", run: "R", compare: "C",
};

function TabBar() {
  const tabs = useStore((s) => s.tabs);
  const selected = useStore((s) => s.selected);
  const ws = useStore((s) => s.workspace);
  const runs = useStore((s) => s.runs);
  const select = useStore((s) => s.select);
  const closeTab = useStore((s) => s.closeTab);
  const closeOthers = useStore((s) => s.closeOtherTabs);
  if (!tabs.length) return null;
  return (
    <div className="tabbar" role="tablist">
      {tabs.map((t) => {
        const path = nodePath(t, ws);
        const running = t.kind === "run" && runs.find((r) => r.run_id === t.id)?.status === "running";
        return (
          <div key={nodeKey(t)} role="tab" aria-selected={sameNode(t, selected)}
            className={`tab ${sameNode(t, selected) ? "active" : ""}`} title={path.join(" › ")}
            onClick={() => select(t)}
            onMouseDown={(e) => { if (e.button === 1) { e.preventDefault(); closeTab(t); } }}
            onDoubleClick={() => closeOthers(t)}>
            <span className={`tab-mark k-${t.kind}`}>{TAB_MARK[t.kind]}</span>
            <span className="tab-label">{path[path.length - 1]}</span>
            {running && <span className="spinner small" />}
            <button className="icon-btn tab-close" title="閉じる（中クリックでも閉じます）"
              onClick={(e) => { e.stopPropagation(); closeTab(t); }}>×</button>
          </div>
        );
      })}
    </div>
  );
}

function Breadcrumb() {
  const selected = useStore((s) => s.selected);
  const ws = useStore((s) => s.workspace);
  if (!selected || !ws) return null;
  return <div className="breadcrumb">{nodePath(selected, ws).filter(Boolean).join(" › ")}</div>;
}

export default function App() {
  const init = useStore((s) => s.init);
  const layout = useStore((s) => s.layout);
  const setLayout = useStore((s) => s.setLayout);
  const error = useStore((s) => s.error);
  const saveState = useStore((s) => s.saveState);
  const undo = useStore((s) => s.undo);
  const selected = useStore((s) => s.selected);
  const closeTab = useStore((s) => s.closeTab);

  useEffect(() => { void init(); }, [init]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if ((e.ctrlKey || e.metaKey) && e.key === "z" && tag !== "INPUT" && tag !== "TEXTAREA") {
        e.preventDefault(); undo();
      }
      // Alt+W で現在のタブを閉じる（Ctrl+W はブラウザのタブを閉じてしまうため）
      if (e.altKey && (e.key === "w" || e.key === "W") && selected) {
        e.preventDefault(); closeTab(selected);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [undo, selected, closeTab]);

  const bottom = layout.bottomCollapsed ? 34 : layout.bottom;
  return (
    <div className="app" style={{ gridTemplateRows: `36px 1fr 4px ${bottom}px` }}>
      <header className="topbar">
        <b>HSR 最速撃破シミュレーター</b>
        <span className="muted">エンジン: sabersim</span>
        <span className="spacer" />
        <span className={`save save-${saveState}`}>
          {saveState === "saved" ? "保存済み" : saveState === "saving" ? "保存中…" : "保存に失敗"}
        </span>
      </header>
      {error && <div className="fatal">{error}<br />app フォルダで <code>python -m hsrgui</code> を起動してから再読み込みしてください。</div>}
      <div className="main" style={{ gridTemplateColumns: `${layout.left}px 4px 1fr 4px ${layout.right}px` }}>
        <aside className="pane left"><Tree /></aside>
        <Splitter dir="col" onDrag={(d) => setLayout({ left: Math.max(180, Math.min(520, layout.left + d)) })} />
        <main className="pane center"><TabBar /><Breadcrumb /><div className="center-body"><Center /></div></main>
        <Splitter dir="col" onDrag={(d) => setLayout({ right: Math.max(240, Math.min(640, layout.right - d)) })} />
        <aside className="pane right"><div className="pane-title">インスペクタ</div><Inspector /></aside>
      </div>
      <Splitter dir="row" onDrag={(d) => !layout.bottomCollapsed && setLayout({ bottom: Math.max(80, Math.min(600, layout.bottom - d)) })} />
      <div className="pane bottom"><Console /></div>
    </div>
  );
}
