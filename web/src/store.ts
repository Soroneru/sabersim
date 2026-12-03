import { create } from "zustand";
import { api } from "./api";
import type {
  BestCurve, EnemyPreset, LogLine, Meta, NodeId, ProfileSummary, Progress, RunDetail, RunSummary, Workspace,
} from "./types";

const LOG_LIMIT = 10000;
const UNDO_LIMIT = 50;
const TABS_KEY = "hsrgui.tabs";

export interface Layout {
  left: number; right: number; bottom: number; bottomCollapsed: boolean;
}

const defaultLayout: Layout = { left: 260, right: 340, bottom: 190, bottomCollapsed: false };

function loadLayout(): Layout {
  try {
    const raw = localStorage.getItem("hsrgui.layout");
    if (raw) return { ...defaultLayout, ...JSON.parse(raw) };
  } catch { /* 初回 */ }
  return defaultLayout;
}

export function nodeKey(n: NodeId): string {
  return "id" in n ? `${n.kind}:${n.id}` : n.kind;
}

export function sameNode(a: NodeId | null, b: NodeId | null): boolean {
  return !!a && !!b && nodeKey(a) === nodeKey(b);
}

function loadTabs(): NodeId[] {
  try {
    const raw = localStorage.getItem(TABS_KEY);
    if (raw) return JSON.parse(raw);
  } catch { /* 初回 */ }
  return [];
}

function saveTabs(tabs: NodeId[]) {
  localStorage.setItem(TABS_KEY, JSON.stringify(tabs));
}

/** 消えた項目（削除したパーティ・Run など）を指すタブを除く */
export function validTabs(tabs: NodeId[], ws: Workspace | null, runs: RunSummary[]): NodeId[] {
  if (!ws) return tabs;
  return tabs.filter((t) => {
    switch (t.kind) {
      case "party": return ws.problem.parties.some((p) => p.id === t.id);
      case "enemy": return ws.problem.enemy_lineups.some((p) => p.id === t.id);
      case "solver": return ws.solvers.some((p) => p.id === t.id);
      case "run": return runs.some((r) => r.run_id === t.id);
      default: return true;
    }
  });
}

interface State {
  meta: Meta | null;
  workspace: Workspace | null;
  saveState: "saved" | "saving" | "error";
  undoStack: Workspace[];
  runs: RunSummary[];
  runCache: Record<string, RunDetail>;
  selected: NodeId | null;
  tabs: NodeId[];
  compareIds: string[];
  profiles: ProfileSummary[];
  presets: EnemyPreset[];
  routeIndex: number;
  entryIndex: number | null;
  progress: Progress | null;
  /** 実行中（とこのセッションで見た）Run の最速AV推移。SSE の best / progress から組み立てる */
  liveCurves: Record<string, BestCurve>;
  logs: LogLine[];
  logFilter: "ALL" | "INFO" | "WARN" | "ERROR";
  layout: Layout;
  error: string | null;

  init: () => Promise<void>;
  select: (n: NodeId | null) => void;
  closeTab: (n: NodeId) => void;
  closeOtherTabs: (n: NodeId) => void;
  pruneTabs: () => void;
  toggleCompare: (runId: string) => void;
  setCompare: (ids: string[]) => void;
  refreshProfiles: () => Promise<void>;
  refreshPresets: () => Promise<void>;
  edit: (fn: (ws: Workspace) => void) => void;
  undo: () => void;
  refreshRuns: () => Promise<void>;
  loadRun: (id: string, force?: boolean) => Promise<RunDetail | null>;
  startRun: (solverId: string) => Promise<void>;
  attachRun: (runId: string) => void;
  stopRun: () => Promise<void>;
  deleteRun: (id: string) => Promise<void>;
  setRoute: (i: number) => void;
  setEntry: (i: number | null) => void;
  log: (level: LogLine["level"], message: string) => void;
  clearLogs: () => void;
  setLogFilter: (f: State["logFilter"]) => void;
  setLayout: (p: Partial<Layout>) => void;
  setError: (e: string | null) => void;
}

let saveTimer: number | undefined;
let eventSource: EventSource | null = null;

function now() {
  return new Date().toLocaleTimeString("ja-JP", { hour12: false });
}

function emptyProgress(runId: string): Progress {
  return { run_id: runId, depth: 0, battles: 0, best_av: null, frontier: 0, elapsed_s: 0 };
}

export const useStore = create<State>((set, get) => ({
  meta: null,
  workspace: null,
  saveState: "saved",
  undoStack: [],
  runs: [],
  runCache: {},
  selected: null,
  tabs: loadTabs(),
  compareIds: [],
  profiles: [],
  presets: [],
  routeIndex: 0,
  entryIndex: null,
  progress: null,
  liveCurves: {},
  logs: [],
  logFilter: "ALL",
  layout: loadLayout(),
  error: null,

  init: async () => {
    try {
      const [meta, workspace, runs] = await Promise.all([api.meta(), api.getWorkspace(), api.listRuns()]);
      set({ meta, workspace, runs });
      get().pruneTabs();
      const first = workspace.problem.parties[0];
      const start: NodeId | null = get().tabs[0] ?? (runs[0] ? { kind: "run", id: runs[0].run_id }
        : first ? { kind: "party", id: first.id } : null);
      get().select(start);
      void get().refreshProfiles();
      void get().refreshPresets();
      get().log("INFO", "ワークスペースを読み込みました");
      // 再読み込みの前から動いている探索があれば、進捗の配信につなぎ直す
      const running = runs.find((r) => r.status === "running");
      if (running) {
        set({ progress: emptyProgress(running.run_id) });
        get().attachRun(running.run_id);
        get().log("INFO", `${running.run_id} は実行中です。進捗の表示につなぎ直しました`);
      }
    } catch (e) {
      set({ error: `サーバに接続できません: ${(e as Error).message}` });
    }
  },

  select: (n) => {
    if (n && !get().tabs.some((t) => sameNode(t, n))) {
      const tabs = [...get().tabs, n];
      saveTabs(tabs);
      set({ tabs });
    }
    const keep = sameNode(get().selected, n);
    set({ selected: n, ...(keep ? {} : { routeIndex: 0, entryIndex: null }) });
    if (n?.kind === "run") void get().loadRun(n.id);
  },

  closeTab: (n) => {
    const tabs = get().tabs;
    const i = tabs.findIndex((t) => sameNode(t, n));
    if (i < 0) return;
    const next = tabs.filter((_, j) => j !== i);
    saveTabs(next);
    set({ tabs: next });
    if (sameNode(get().selected, n)) {
      const fallback = next[Math.min(i, next.length - 1)] ?? null;
      set({ selected: fallback, routeIndex: 0, entryIndex: null });
      if (fallback?.kind === "run") void get().loadRun(fallback.id);
    }
  },

  closeOtherTabs: (n) => {
    saveTabs([n]);
    set({ tabs: [n] });
    get().select(n);
  },

  pruneTabs: () => {
    const { tabs, workspace, runs, selected } = get();
    const next = validTabs(tabs, workspace, runs);
    if (next.length !== tabs.length) {
      saveTabs(next);
      set({ tabs: next });
      if (selected && !next.some((t) => sameNode(t, selected))) {
        set({ selected: next[next.length - 1] ?? null, routeIndex: 0, entryIndex: null });
      }
    }
  },

  toggleCompare: (runId) => {
    const ids = get().compareIds;
    set({ compareIds: ids.includes(runId) ? ids.filter((x) => x !== runId) : [...ids, runId] });
  },
  setCompare: (ids) => set({ compareIds: ids }),

  refreshProfiles: async () => {
    try { set({ profiles: await api.listProfiles() }); } catch (e) {
      get().log("ERROR", `取り込み済みデータの一覧を読めません: ${(e as Error).message}`);
    }
  },

  refreshPresets: async () => {
    try { set({ presets: await api.listPresets() }); } catch (e) {
      get().log("ERROR", `敵プリセットを読めません: ${(e as Error).message}`);
    }
  },

  edit: (fn) => {
    const ws = get().workspace;
    if (!ws) return;
    const next = structuredClone(ws);
    fn(next);
    set({ workspace: next, saveState: "saving",
      undoStack: [...get().undoStack, ws].slice(-UNDO_LIMIT) });
    get().pruneTabs();
    window.clearTimeout(saveTimer);
    saveTimer = window.setTimeout(async () => {
      try {
        await api.putWorkspace(get().workspace!);
        set({ saveState: "saved" });
      } catch (e) {
        set({ saveState: "error" });
        get().log("ERROR", `保存に失敗しました: ${(e as Error).message}`);
      }
    }, 300);
  },

  undo: () => {
    const stack = get().undoStack;
    if (!stack.length) return;
    const prev = stack[stack.length - 1];
    set({ workspace: prev, undoStack: stack.slice(0, -1), saveState: "saving" });
    get().pruneTabs();
    window.clearTimeout(saveTimer);
    saveTimer = window.setTimeout(async () => {
      await api.putWorkspace(prev);
      set({ saveState: "saved" });
    }, 300);
  },

  refreshRuns: async () => {
    const runs = await api.listRuns();
    set({ runs, compareIds: get().compareIds.filter((id) => runs.some((r) => r.run_id === id)) });
    get().pruneTabs();
  },

  loadRun: async (id, force = false) => {
    const cached = get().runCache[id];
    if (cached && !force && cached.status !== "running") return cached;
    try {
      const detail = await api.getRun(id);
      set({ runCache: { ...get().runCache, [id]: detail } });
      return detail;
    } catch (e) {
      get().log("ERROR", `Run ${id} を読み込めません: ${(e as Error).message}`);
      return null;
    }
  },

  startRun: async (solverId) => {
    try {
      const run = await api.createRun(solverId);
      set({ runs: [run, ...get().runs], progress: emptyProgress(run.run_id) });
      get().log("INFO", `${run.run_id} を開始しました（${run.summary}）`);
      get().attachRun(run.run_id);
    } catch (e) {
      get().log("ERROR", `探索を開始できません: ${(e as Error).message}`);
    }
  },

  attachRun: (runId) => {
    eventSource?.close();
    const es = new EventSource(`/api/runs/${runId}/events`);
    eventSource = es;
    // SSE は先頭から流し直すので、推移も作り直す（再接続でも重複しない）
    const setCurve = (fn: (c: BestCurve) => BestCurve) => {
      const cur = get().liveCurves[runId] ?? { points: [], end_battles: 0 };
      set({ liveCurves: { ...get().liveCurves, [runId]: fn(cur) } });
    };
    es.onopen = () => setCurve(() => ({ points: [], end_battles: 0 }));
    es.onmessage = async (ev) => {
      const rec = JSON.parse(ev.data);
      if (rec.kind === "progress") {
        set({ progress: { run_id: runId, depth: rec.depth, battles: rec.battles,
          best_av: rec.best_av, frontier: rec.frontier, elapsed_s: rec.elapsed_s } });
        setCurve((c) => ({ ...c, end_battles: Math.max(c.end_battles, rec.battles) }));
      } else if (rec.kind === "best") {
        setCurve((c) => {
          const last = c.points[c.points.length - 1];
          if (last && rec.best_av >= last[1] - 1e-9) return c;
          return { points: [...c.points, [rec.battles, rec.best_av]],
            end_battles: Math.max(c.end_battles, rec.battles) };
        });
      } else if (rec.kind === "log") {
        get().log(rec.level, `[${runId}] ${rec.message}`);
      } else if (rec.kind === "done") {
        es.close();
        eventSource = null;
        await get().refreshRuns();
        await get().loadRun(runId, true);
        const sel = get().selected;
        if (!sel || sel.kind !== "run" || sel.id === runId) get().select({ kind: "run", id: runId });
      }
    };
    es.onerror = () => { /* EventSource は自動で再接続する */ };
  },

  stopRun: async () => {
    const running = get().runs.find((r) => r.status === "running");
    if (!running) return;
    await api.stopRun(running.run_id);
    get().log("WARN", `${running.run_id} に停止を要求しました（次の深さの区切りで止まります）`);
  },

  deleteRun: async (id) => {
    try {
      await api.deleteRun(id);
      const cache = { ...get().runCache };
      delete cache[id];
      set({ runCache: cache });
      await get().refreshRuns();
    } catch (e) {
      get().log("ERROR", (e as Error).message);
    }
  },

  setRoute: (i) => set({ routeIndex: i, entryIndex: null }),
  setEntry: (i) => set({ entryIndex: i }),
  log: (level, message) =>
    set({ logs: [...get().logs, { t: now(), level, message }].slice(-LOG_LIMIT) }),
  clearLogs: () => set({ logs: [] }),
  setLogFilter: (f) => set({ logFilter: f }),
  setLayout: (p) => {
    const layout = { ...get().layout, ...p };
    localStorage.setItem("hsrgui.layout", JSON.stringify(layout));
    set({ layout });
  },
  setError: (e) => set({ error: e }),
}));

export function newId(prefix: string) {
  return `${prefix}-${Math.random().toString(36).slice(2, 8)}`;
}
