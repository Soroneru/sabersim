import { describe, expect, it } from "vitest";
import { nodeKey, sameNode, validTabs } from "./store";
import type { NodeId, RunSummary, Workspace } from "./types";

const ws = {
  problem: { parties: [{ id: "p1" }], enemy_lineups: [{ id: "e1" }] },
  solvers: [{ id: "s1" }],
} as unknown as Workspace;
const runs = [{ run_id: "R-0001" }] as RunSummary[];

describe("tabs", () => {
  it("nodeKey distinguishes kinds and ids", () => {
    expect(nodeKey({ kind: "run", id: "R-0001" })).toBe("run:R-0001");
    expect(nodeKey({ kind: "import" })).toBe("import");
    expect(sameNode({ kind: "party", id: "a" }, { kind: "party", id: "a" })).toBe(true);
    expect(sameNode({ kind: "party", id: "a" }, { kind: "enemy", id: "a" })).toBe(false);
    expect(sameNode(null, { kind: "import" })).toBe(false);
  });

  it("validTabs drops tabs whose target was deleted", () => {
    const tabs: NodeId[] = [
      { kind: "party", id: "p1" }, { kind: "party", id: "gone" }, { kind: "run", id: "R-0001" },
      { kind: "run", id: "R-0002" }, { kind: "compare" }, { kind: "solver", id: "s1" },
    ];
    expect(validTabs(tabs, ws, runs).map(nodeKey)).toEqual(["party:p1", "run:R-0001", "compare", "solver:s1"]);
  });
});
