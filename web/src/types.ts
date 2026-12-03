// サーバ（app/hsrgui/models.py, bridge.py）と揃えた型

export type Element =
  | "physical" | "fire" | "ice" | "lightning" | "wind" | "quantum" | "imaginary";

export interface StatDelta {
  spd_flat: number; atk_pct: number; hp_pct: number; crit_rate: number; crit_dmg: number;
  break_effect: number; energy_regen: number; effect_hit: number; dmg_pct: number;
}

export interface PartyDef {
  id: string; name: string;
  source: "default" | "enka" | "profile";
  enka_file: string | null;
  /** source="profile": キャラは この UID の取り込みデータ（キャラごとに最新）から取る */
  uid?: string | null;
  /** 古い形の名残（1回分の取り込み）。uid が無いときだけ使う */
  profile_id?: string | null;
  members?: number[];
  records?: unknown[] | null;
  order: string[];
  deltas: Record<string, Partial<StatDelta>>;
  techniques?: Record<string, boolean>;
  /** source="profile": avatar_id -> 装備（光円錐 + 遺物6部位の ID をそのまま持つ） */
  loadouts?: Record<string, Loadout>;
}

// ---- 装備の付け替え ----
export type RelicSlot = "head" | "hands" | "body" | "feet" | "sphere" | "rope";
export interface LightConeChoice { tid: number; level: number; superimpose: number }
export interface Loadout {
  light_cone?: LightConeChoice | null;
  /** 部位 -> 所持品の遺物 ID。null は「外す」。載っていない部位は取り込んだときのまま */
  relics?: Partial<Record<RelicSlot, string | null>>;
}
export interface RelicStat { property: string; value: number; count?: number; step?: number }
export interface Relic {
  id: string; relic_id: number | null; relic_name: string | null; slot: RelicSlot; level: number;
  set_id: number; set_name: string | null; main_stat: RelicStat; substats: RelicStat[];
}
export interface InventoryRelic extends Relic {
  origin: "import" | "manual";
  worn_by: [number, RelicSlot] | null;
  worn_by_name?: string | null;
}
export interface Inventory { uid: string; relics: InventoryRelic[] }
export interface LightConeEntry {
  tid: number; name: string | null; rarity: number | null; path: string | null;
  implemented: boolean; has_stats: boolean;
}
export interface RelicSetEntry {
  set_id: number; name: string | null; kind: "tunnel" | "ornament"; desc: string[];
  implemented_pieces: number | null;
}
export interface RelicCatalog {
  sets: RelicSetEntry[];
  slots: { slot: RelicSlot; label: string; main_options: { property: string; value: number }[] }[];
  substats: { property: string; roll: number }[];
}
export interface EquipmentView {
  light_cone: {
    tid: number; name: string | null; level: number; superimpose: number;
    base_stats: Record<string, number>; implemented: boolean;
  } | null;
  relics: Partial<Record<RelicSlot, Relic>>;
  relic_sets: { set_id: number; set_name: string | null; pieces: number; kind: string;
    active: boolean; implemented_pieces: number | null;
    /** 戦闘前のステータスで決まる発動条件（無いセットは null / 古いサーバーは undefined） */
    condition?: { label: string; met: boolean } | null }[];
  notes: string[];
  /** 部位 -> 同じ遺物を着けているほかのキャラ名 */
  duplicates?: Partial<Record<RelicSlot, string[]>>;
}

export interface EnemyDef {
  name: string; hp: number; spd: number; level: number; max_toughness: number;
  weaknesses: string[]; res: Record<string, number>; flat_damage: number;
}

export interface WaveDef { enemies: EnemyDef[] }
export interface EnemyLineup { id: string; name: string; waves: WaveDef[] }
export interface Problem { parties: PartyDef[]; enemy_lineups: EnemyLineup[] }

/** "action" / "ally_target.skill" / "attack_target.basic" など（種類.行動） */
export type CharacterDecisionKind = string;
export type CharacterDecisions = Record<string, boolean>;
export interface DecisionConfig {
  ultimate_order: boolean;
  enemy_target: "rng" | "search";
  characters: Record<string, CharacterDecisions>;
}

export interface SolverConfig {
  id: string; name: string; party_id: string; enemy_lineup_id: string;
  algorithm: "beam"; width: number; max_battles: number; max_seconds: number | null;
  max_depth: number; max_time: number; target_rounds: number | null;
  crit_mode: "expected" | "always"; score: "av" | "burst"; top_k: number;
  workers: number | null;
  decisions?: DecisionConfig;
}

export interface Workspace { problem: Problem; solvers: SolverConfig[] }

export interface Meta {
  elements: Element[]; enka_files: string[]; providers: string[]; stat_delta_fields: (keyof StatDelta)[];
  round1_av: number; round_av: number;
}

export interface MemberPreview {
  slot: number; name: string; element: string; path: string; eidolon: number; level: number;
  max_energy: number; initial_av: number | null; has_manual_delta: boolean;
  has_profile_delta?: boolean;
  technique_available?: boolean; use_technique?: boolean;
  decision_kinds?: CharacterDecisionKind[];
  stats: Record<string, number>;
  avatar_id?: number;
  equipment?: EquipmentView;
  /** 実装済みキットの名前。null は代役（取り込みデータの編成だけ） */
  kit?: string | null;
}
export interface RosterCharacter {
  avatar_id: number; name: string | null; fetched_at: string;
  /** 最後に取り込んだときの装備 */
  loadout: Loadout;
}
export interface Roster { uid: string; characters: RosterCharacter[] }
export interface RelicCandidates {
  current: Record<string, number>;
  candidates: { id: string; stats: Record<string, number>; relic_sets: { set_id: number; pieces: number }[] }[];
}
export interface PartyPreview {
  members: MemberPreview[];
  notes: { label: string; status: string; missing: string[] }[];
  duplicate_relics?: number;
}

export interface BuffView {
  name: string; duration: number | null; stacks: number;
  /** エンジン上の数値（層数を掛けた合計）。古い結果には無い */
  effects?: Record<string, number>;
  tick_timing?: string | null; owner?: string | null; source?: string | null;
}
export interface UnitState {
  name: string; side: "ally" | "enemy"; spd: number; av_remaining: number | null;
  hp: number; max_hp: number; alive: boolean; buffs: BuffView[];
  energy?: number; max_energy?: number;
  toughness?: number; max_toughness?: number; broken?: boolean; weaknesses?: string[];
}
export interface Snapshot { sp: number; allies: UnitState[]; enemies: UnitState[] }

export interface TimelineEntry {
  index: number; av: number; round: number; depth: number;
  turn_id?: number | string; turn_owner: string; turn_kind: string; turn_phase: string;
  actor: string; action: string; target: string; damage: number;
  action_label?: string;
  damage_parts: { target: string; value: number; kind: string }[];
  sp_after: number | string; sp_delta: number | string; energy_after: number | string;
  toughness_dealt: number; broke: string; healing: number;
  dmg_coeffs: Record<string, number | string>;
  actor_stats: Record<string, string | number>;
  before: Snapshot; after: Snapshot | null;
}

export interface Decision {
  index: number; actor: string; kind: string; options: unknown[]; chosen: unknown;
  from_script: boolean; elapsed_av: number;
}

export interface Route {
  outcome: "victory" | "defeat" | "timeout"; clear_av: number; rounds: number;
  waves_cleared: number; total_waves: number; enemy_hp_total: number; enemy_hp_removed: number;
  sp_used: number; ult_count: number; script: unknown[]; full_script: unknown[];
  decisions: Decision[]; timeline: TimelineEntry[]; round_boundaries: number[];
  units: { allies: string[]; memosprites?: string[]; enemies: string[][] };
}

export interface RunSummary {
  run_id: string; solver_id: string; solver_name: string; summary: string;
  status: "running" | "done" | "cancelled" | "failed";
  best_clear_av: number | null; best_outcome: string | null;
  started_at: string; finished_at: string | null;
}

export interface RunDetail extends RunSummary {
  snapshot: { solver: SolverConfig; party: PartyDef; lineup: EnemyLineup };
  result: null | {
    routes: Route[];
    /** 最速撃破AVの推移（この機能より前の Run には無い） */
    curve?: BestCurve;
    stats: {
      battles: number; pruned: number | null; dropped: number | null; depth: number;
      truncated: boolean; stopped_by: string | null; seconds: number; cancelled: boolean;
      victories_found: number; kit_default_av: number | null; kit_default_outcome: string | null;
    };
  };
  error?: string;
  /** 手順エディタで保存した Run の出どころ */
  derived_from?: { run_id: string; route: number; edits: number; base_clear_av: number };
}

export type NodeId =
  | { kind: "import" }
  | { kind: "inventory" }
  | { kind: "presets" }
  | { kind: "compare" }
  | { kind: "party"; id: string }
  | { kind: "enemy"; id: string }
  | { kind: "stage" }
  | { kind: "solver"; id: string }
  | { kind: "run"; id: string };

/** 探索中の最速撃破AVの推移。points は [累積戦闘数, その時点までの最速AV] */
export interface BestCurve { points: [number, number][]; end_battles: number }

export interface LogLine { t: string; level: "INFO" | "WARN" | "ERROR"; message: string }
export interface Progress {
  run_id: string; depth: number; battles: number; best_av: number | null;
  frontier: number; elapsed_s: number;
}

// ---- 取り込み（M2） ----
export interface ProfileSummary {
  id: string; provider: "enka" | "mihomo"; uid: string; label: string; fetched_at: string;
  nickname: string | null; level: number | null;
  characters: { avatar_id: number; name: string | null }[];
}
export interface CharacterView {
  avatar_id: number; name: string | null; tag: string | null; level: number; eidolon: number;
  assist: boolean; element: string | null; path: string | null; max_energy?: number;
  light_cone: { name: string | null; superimpose: number; level: number } | null;
  relic_sets: { set_id: number; set_name: string | null; pieces: number }[];
  kit: string | null; missing: string[];
  stats: Record<string, number> | null;
  reference_stats: Record<string, number> | null;
  override: Partial<StatDelta> | null;
  error: string | null;
}
export interface ProfileDetail extends Omit<ProfileSummary, "characters"> {
  characters: CharacterView[]; cached?: boolean;
}

export interface EnemyPreset {
  id: string; name: string; category: "boss" | "elite" | "mob" | "other";
  note: string; builtin: boolean; enemy: EnemyDef;
}

export interface CompareRow {
  run_id: string; summary: string; status: string; outcome: string | null;
  clear_av: number | null; rounds: number | null; sp_used: number | null; ult_count: number | null;
  actions: number | null; battles: number | null; seconds: number | null; truncated: boolean | null;
  diff: Record<string, number | null>;
}
export interface CompareResult {
  runs: CompareRow[];
  condition_diff: { path: string; values: unknown[] }[];
}
