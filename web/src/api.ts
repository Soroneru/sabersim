import type {
  CompareResult, EnemyPreset, Inventory, InventoryRelic, LightConeEntry, RelicCatalog, RelicCandidates, RelicSlot, Roster, ProfileDetail, ProfileSummary, StatDelta,
  EnemyLineup, Meta, PartyDef, PartyPreview, RunDetail, RunSummary, Workspace,
} from "./types";
import type { ChainResult, StepsInfo, WhatIfResult } from "./views/StepEditor";

async function call<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const j = await res.json();
      if (j?.detail) detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch { /* 本文が JSON でない */ }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  meta: () => call<Meta>("GET", "/api/meta"),
  getWorkspace: () => call<Workspace>("GET", "/api/workspace"),
  putWorkspace: (ws: Workspace) => call<{ ok: boolean }>("PUT", "/api/workspace", ws),
  previewParty: (p: PartyDef) => call<PartyPreview>("POST", "/api/preview/party", p),
  relicCandidates: (party: PartyDef, avatar_id: number, slot: RelicSlot) =>
    call<RelicCandidates>("POST", "/api/preview/relic-candidates", { party, avatar_id, slot }),
  previewTurnOrder: (party: PartyDef, lineup: EnemyLineup) =>
    call<{ av: number; name: string; side: string; round: number }[]>(
      "POST", "/api/preview/turn-order", { party, lineup }),
  listRuns: () => call<RunSummary[]>("GET", "/api/runs"),
  createRun: (solver_id: string) => call<RunSummary>("POST", "/api/runs", { solver_id }),
  getRun: (id: string) => call<RunDetail>("GET", `/api/runs/${id}`),
  stopRun: (id: string) => call<{ ok: boolean }>("POST", `/api/runs/${id}/stop`),
  deleteRun: (id: string) => call<{ ok: boolean }>("DELETE", `/api/runs/${id}`),
  compareRuns: (ids: string[]) =>
    call<CompareResult>("GET", `/api/runs/compare?ids=${ids.map(encodeURIComponent).join(",")}`),

  steps: (id: string, route: number) => call<StepsInfo>("GET", `/api/runs/${id}/steps?route=${route}`),
  whatIf: (id: string, req: { route: number; index: number; choice: string | null }) =>
    call<WhatIfResult>("POST", `/api/runs/${id}/whatif`, req),
  chain: (id: string, req: { route: number; edits: [unknown, string | null][] }) =>
    call<ChainResult>("POST", `/api/runs/${id}/chain`, req),
  saveChain: (id: string, req: { route: number; edits: [unknown, string | null][] }) =>
    call<{ run_id: string; clear_av: number; outcome: string; edits: number }>("POST", `/api/runs/${id}/chain/save`, req),

  listProfiles: () => call<ProfileSummary[]>("GET", "/api/profiles"),
  fetchProfile: (uid: string, source: string) =>
    call<ProfileDetail>("POST", "/api/profiles/fetch", { uid, source }),
  getProfile: (id: string) => call<ProfileDetail>("GET", `/api/profiles/${id}`),
  setProfileLabel: (id: string, label: string) =>
    call<ProfileSummary>("PATCH", `/api/profiles/${id}`, { label }),
  setProfileOverride: (id: string, avatarId: number, delta: Partial<StatDelta>) =>
    call<ProfileDetail>("PATCH", `/api/profiles/${id}/${avatarId}`, delta),
  deleteProfile: (id: string) => call<{ ok: boolean }>("DELETE", `/api/profiles/${id}`),

  lightConeCatalog: () => call<LightConeEntry[]>("GET", "/api/catalog/light-cones"),
  relicCatalog: () => call<RelicCatalog>("GET", "/api/catalog/relics"),
  getRoster: (uid: string) => call<Roster>("GET", `/api/roster/${uid}`),
  getInventory: (uid: string) => call<Inventory>("GET", `/api/inventory/${uid}`),
  addRelic: (uid: string, req: { set_id: number; slot: string; main_property: string;
    substats: { property: string; value: number; count?: number }[] }) =>
    call<InventoryRelic>("POST", `/api/inventory/${uid}/relics`, req),
  deleteRelic: (uid: string, id: string) =>
    call<{ ok: boolean }>("DELETE", `/api/inventory/${uid}/relics/${id}`),

  listPresets: () => call<EnemyPreset[]>("GET", "/api/presets/enemies"),
  createPreset: (p: EnemyPreset) => call<EnemyPreset>("POST", "/api/presets/enemies", p),
  updatePreset: (p: EnemyPreset) => call<EnemyPreset>("PUT", `/api/presets/enemies/${p.id}`, p),
  deletePreset: (id: string) => call<{ ok: boolean }>("DELETE", `/api/presets/enemies/${id}`),
};
