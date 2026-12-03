# 設計書：HSR 最速撃破シミュレーター（仮称 `hsr-sim`）

- 版: 0.2（UIをIDE型4エリア構成に変更）
- 作成日: 2026-11-27
- 関連文書: [requirements.md](./requirements.md) / [tasks.md](./tasks.md)

---

## 1. 技術スタックの選定

### 1.1 採用構成

**Python 計算エンジン + FastAPI（ローカルサーバ） + React / TypeScript（Vite）のローカルWebアプリ**

| 層 | 技術 | 役割 |
|---|---|---|
| 計算エンジン | Python 3.12、標準ライブラリ + `pydantic`（入出力モデルのみ） | 戦闘シミュレーション・探索。Web非依存の純粋パッケージ |
| API層 | FastAPI + Uvicorn、`httpx`（外部API取得） | エンジンをHTTPで公開、外部API取得、JSON保存 |
| フロントエンド | React 18 + TypeScript + Vite、Zustand（状態）、TanStack Query（通信）、`react-resizable-panels`（4エリア分割）、`react-arborist`（ツリー）、SVG自作タイムライン + uPlot（推移グラフ）、Tailwind CSS（ダークテーマのデザイントークン） | IDE型4エリアGUI |
| パッケージ管理 | `uv`（Python）、`pnpm`（Node） | 再現可能なセットアップ |
| テスト | `pytest` + `hypothesis`（エンジン）、Vitest + Testing Library（UI）、Playwright（E2E, M4） | |
| 型共有 | FastAPI の OpenAPI から `openapi-typescript` で TS 型を自動生成 | 型ずれ防止 |

起動は `uv run hsr-sim serve` の1コマンドとし、ビルド済みのフロントエンドを FastAPI が静的配信して既定ブラウザを開く。開発時は Vite の dev server と FastAPI を並行起動する。

### 1.2 選定理由

1. **計算式の試行錯誤が速い**: HSRのダメージ式・キャラ固有挙動は検証と修正の繰り返しになる。Python は式をそのまま書け、`pytest` で手計算表と突き合わせやすい。
2. **性能は設計で足りる**: 探索の計算量は「ビーム幅 × 決定点数 × 分岐数」。標準ケースで ビーム幅256 × 決定点〜60 × 分岐〜6 ≒ 10万ノード。1ノードの展開を 50µs 以内に抑えれば数秒で終わる（状態のコピーを軽くする設計は §6.2）。足りなくなった場合は、エンジンの境界が明確なので、ホットパス（状態遷移とダメージ計算）だけを Rust（PyO3）に移すことができる。
3. **GUIはWeb技術が最も作りやすい**: タイムライン・ゲージ・比較表のようなリッチ表示は React + SVG が最も柔軟で、資料も多い。
4. **セットアップが容易**: Python と Node が入っていれば動く。将来は `pywebview` + PyInstaller でデスクトップアプリ化（単一実行ファイル）も可能。

### 1.3 比較した代替案

| 案 | 評価 | 不採用理由 |
|---|---|---|
| Tauri + Rust/TS | 最速・配布が軽い | 計算式の試行錯誤とキャラ追加のたびに Rust の型設計が重くなる。MVPまでの速度を優先 |
| Python + PySide6 | 単一言語 | タイムラインのような独自描画の手間が大きい |
| Streamlit | 最も手早い | IDE型の4エリア・ツリー・タブ・ストリーミングログのような双方向UIに向かない |

---

## 2. 全体アーキテクチャ

```
┌──────────────────────── ブラウザ（127.0.0.1） ────────────────────────┐
│  React/TS ─ 左:ツリー │ 中央:コンテキストビュー │ 右:インスペクタ │ 下:コンソール │
└────────────────────────────┬───────────────────────────────────────┘
                             │ REST + SSE（探索進捗）
┌────────────────────────────┴───────────────────────────────────────┐
│ server (FastAPI)                                                     │
│   routers/  profiles | presets | problems | solvers | runs | simulate│
│   services/ importer(Mihomo/Enka) | storage(JSON) | run_manager     │
└────────────────────────────┬───────────────────────────────────────┘
                             │ Pythonの関数呼び出しのみ（HTTPを知らない）
┌────────────────────────────┴───────────────────────────────────────┐
│ engine (hsrsim)  ※外部依存なしの純粋ライブラリ                       │
│   model/   Unit, Stats, Buff, BattleState                            │
│   core/    timeline(AV) | resources(SP/EP) | damage | toughness     │
│   kits/    GenericKit | 個別キャラ | 光円錐 | 遺物セット              │
│   ai/      敵行動モデル | ターゲット選択                               │
│   search/  beam_search | evaluator | dedup                           │
│   replay/  シーケンス再生 → ActionLog                                 │
└────────────────────────────────────────────────────────────────────┘
        ▲ data/ (JSON: キャラ倍率表, 光円錐, 遺物セット, 敵プリセット, 定数表)
```

依存の向きは `web → server → engine` の一方向のみ。`engine` は `server` / `fastapi` / `httpx` を import してはならない（CI の import-linter で検査）。

### 2.1 リポジトリ構成

```
hsr-sim/
├── engine/                 # Pythonパッケージ hsrsim
│   ├── src/hsrsim/
│   │   ├── model/          # データモデル
│   │   ├── core/           # タイムライン・リソース・ダメージ・靭性
│   │   ├── kits/           # キャラ・光円錐・遺物セットの実装
│   │   ├── ai/             # 敵行動・ターゲット選択
│   │   ├── search/         # 探索
│   │   ├── replay/         # リプレイ実行
│   │   └── io/             # JSONスキーマ（pydantic）と読込
│   └── tests/
├── server/                 # FastAPIアプリ hsrsim_server
│   ├── src/hsrsim_server/
│   └── tests/
├── web/                    # React + TS
│   └── src/{panes,components,api,store}/
├── data/
│   ├── characters/*.json   # キット定義
│   ├── lightcones/*.json
│   ├── relicsets/*.json
│   ├── enemies/*.json      # 敵プリセット
│   ├── constants.json      # レベル係数・撃破係数など
│   └── samples/            # サンプルビルド・シナリオ
├── user_data/              # 実行時生成（.gitignore）: profiles/, problems/, solvers/, runs/, cache/
└── docs/
```

---

## 3. ドメインモデル（engine/model）

### 3.1 主要な型

```python
class Element(StrEnum): PHYSICAL, FIRE, ICE, LIGHTNING, WIND, QUANTUM, IMAGINARY
class ActionType(StrEnum): BASIC, SKILL, ULT, FOLLOW_UP, ENEMY, SUMMON, EXTRA_TURN

@dataclass(frozen=True, slots=True)
class StatBlock:               # 最終ステータス（戦闘外）
    hp: float; atk: float; def_: float; spd: float
    crit_rate: float; crit_dmg: float
    break_effect: float; energy_regen: float   # ERは 1.0 + x
    effect_hit: float; effect_res: float; outgoing_healing: float
    dmg_bonus: dict[Element | Literal["all"], float]

@dataclass(frozen=True, slots=True)
class BuildProfile:            # 外部API/プリセットから来る正規化済みビルド
    character_id: str; level: int; eidolon: int
    trace_levels: dict[str, int]        # basic/skill/ult/talent
    unlocked_traces: frozenset[str]
    light_cone: LightConeRef | None
    relic_sets: dict[str, int]          # set_id -> 装備数
    stats: StatBlock                    # ショーケース最終値
    manual_delta: StatDelta             # 手動補正（FR-IMP-06）
    source: Literal["mihomo", "enka", "preset", "manual"]

@dataclass(slots=True)
class Unit:                    # 戦闘中ユニット（味方・敵・召喚物共通）
    uid: int; side: Literal["ally", "enemy", "summon"]
    base_stats: StatBlock
    hp: float; max_hp: float
    av: float                  # 次の行動までの残りAV
    ep: float; max_ep: float   # 敵は0
    toughness: float; max_toughness: float; weaknesses: frozenset[Element]
    broken: bool; buffs: tuple[Buff, ...]
    alive: bool

@dataclass(frozen=True, slots=True)
class Buff:
    id: str; source_uid: int
    modifiers: tuple[Modifier, ...]     # (stat, value, kind=flat|pct)
    duration: int | None                # ターン数。None=永続
    tick_on: Literal["owner_turn_start", "owner_turn_end", "source_turn_start"]
    stacks: int; max_stacks: int
```

### 3.2 BattleState（探索ノードの中身）

```python
@dataclass(slots=True)
class BattleState:
    elapsed_av: float          # 戦闘開始からの累積AV
    wave: int
    sp: int; sp_max: int
    units: tuple[Unit, ...]    # 味方4 + 敵 + 召喚物
    pending: tuple[PendingAction, ...]   # 割り込み待ち（必殺技・追加攻撃）
    rng_state: int             # 決定性のための乱数状態（期待値モードでは未使用）
    log: LogNode | None        # 行動ログ（親へのポインタで共有、§6.2）
```

ステータスは「`base_stats` + 有効なバフの合算」を都度計算し、計算結果はユニット単位でキャッシュ（バフ変更時に無効化）する。

### 3.3 ワークスペースモデル（GUIのツリーと1対1対応）

GUI左ツリーの3ルートに合わせ、保存単位を次の3種類に分ける。いずれも `server` 側で JSON ファイルとして保存し、エンジンには `Scenario` + `SearchConfig` に組み立てて渡す。

```python
@dataclass
class Problem:                       # ツリー「問題定義 (Problem)」
    parties:  dict[str, Party]       # 味方パーティ（4枠・配置順、各枠は BuildProfile + 手動補正）
    enemy_lineups: dict[str, EnemyLineup]   # 敵編成（waves: list[Wave]）
    stages:   dict[str, StageEnv]    # ステージ環境バフ（条件 + 効果）

@dataclass
class SolverConfig:                  # ツリー「ソルバー設定 (Solver)」
    id: str; name: str
    party_id: str; enemy_lineup_id: str; stage_id: str | None   # 解く問題の紐付け
    algorithm: Literal["beam"] = "beam"   # 将来 "astar" | "dfs_bnb" を追加
    params: SearchConfig             # §6.3（ビーム幅・上限行動数・会心モード等）

@dataclass
class Run:                           # ツリー「求解結果 (Results)」
    run_id: str                      # 例: R-0007（連番）
    solver_id: str
    snapshot: RunSnapshot            # 実行時点の Problem 部分と SolverConfig の完全なコピー
    summary: str                     # 例: "Beam w=256 / 期待値 / 3R"
    status: Literal["running", "done", "cancelled", "failed"]
    best_clear_av: float | None
    result: SearchResult | None
    started_at: datetime; finished_at: datetime | None
```

- **Run はスナップショットを持つ**: 実行後に問題定義やソルバー設定を編集しても、過去の Run の結果と条件は変わらない。比較（FR-GUI-28）では2つの Run のスナップショット差分（例: 「キャラA 速度 +2」「ビーム幅 128→256」）も表示する。
- 保存先: `user_data/problems/*.json`、`user_data/solvers/*.json`、`user_data/runs/{run_id}.json`。結果JSONが大きくなる場合は `timeline` を別ファイルに分けて遅延読込する。

---

## 4. 戦闘ロジック（engine/core）

### 4.1 AVタイムライン

- 初期値: 戦闘開始時、各ユニット `av = 10000 / spd`。
- **進行**: 全生存ユニットの `av` の最小値 `m` を求め、`elapsed_av += m`、全ユニットの `av -= m`。`av == 0` のユニットがターンを得る。
- **同値の順序**: `av` が等しい場合は (1) 味方 > 敵、(2) 配置順（スロット番号の小さい方）で決める。ゲーム内挙動と相違があれば `constants.json` の設定で切り替え可能にする。
- **ターン終了後**: 行動したユニットの `av = 10000 / 現在spd`。
- **速度変化**: `av_new = av_old × spd_old / spd_new`（FR-SIM-02）。
- **行動順繰り上げ X%**: `av = max(0, av − 10000/spd × X)`。**遅延 X%**: `av += 10000/spd × X`。
- **ラウンド**: 第1ラウンドの境界は `elapsed_av = 150`、以降100ごと。`round_of(av) = 0 if av < 150 else 1 + floor((av − 150) / 100)`（0始まり）。境界ちょうどに行動するユニットの扱いは定数で切り替え可能にし、テストで固定する。
- **ウェーブ切替**: 全敵撃破時に次ウェーブの敵を `av = 10000/spd` で生成。味方の `av` は維持（設定で切替可）。

すべて `core/timeline.py` の純粋関数として実装し、`BattleState` を受け取って新しい値を返す。

### 4.2 行動の処理パイプライン

ターンを得たユニットに対し、以下の固定フェーズで処理する。各フェーズで `EventBus` にイベントを発行し、キット・光円錐・遺物・環境バフはイベントを購読して効果を差し込む。

```
TURN_START        バフのターン開始処理、DoT
  └ ULT_WINDOW    ← 決定点A: EP満タンの味方が必殺技を割り込むか
DECIDE            ← 決定点B: 通常 / スキル（味方のみ。敵は ai/ で決定）
BEFORE_ACTION
ACTION            ダメージ・靭性・回復・バフ付与
AFTER_HIT         追加攻撃の予約（pending に積む）
AFTER_ACTION      SP/EP 加算、撃破判定、ウェーブ判定
  └ PENDING       予約済みの追加攻撃・必殺技を順に解決
TURN_END          バフの持続ターン減少
  └ ULT_WINDOW    ← 決定点A（次ユニットのターン前）
```

必殺技は「いつでも割り込める」ゲーム仕様だが、効果が変わるのは「誰かの行動の前」に限られるため、決定点A は **各ターンの直前** にのみ置く。これで分岐数を抑えつつ実質的な最適性を保つ。

イベント一覧（主なもの）: `BATTLE_START`, `WAVE_START`, `TURN_START`, `BEFORE_ACTION`, `ON_HIT`, `ON_DAMAGE`, `ON_BREAK`, `ON_KILL`, `AFTER_ACTION`, `ON_ULT`, `TURN_END`, `ON_SPD_CHANGE`, `ON_SP_CHANGE`。

### 4.3 SP / EP

- SP: 初期3、上限5（`sp_max` はキャラ効果で拡張可）。通常 +1、スキル −1（キットで上書き可）。上限超過分は切り捨て。`sp < コスト` のスキルは選択肢から除外。
- EP: `ep += base × energy_regen`。既定の基礎値は 通常20 / スキル30 / 必殺技5 / 撃破時10 / 被弾時はデータで定義（敵攻撃ごとの値）。上限で切り捨て。必殺技発動時に `ep = 0`（キットで上書き可）。
- 値はすべて `data/characters/*.json` で上書き可能。

### 4.4 ダメージ計算

```
DMG = Base × DmgBonus × DefMult × ResMult × Vuln × DmgReduction × BrokenMult × Crit

Base         = Σ(倍率 × 参照ステータス) + 固定値
DmgBonus     = 1 + Σ(与ダメ%：全体 + 属性 + 行動種別)
DefMult      = (Lv_atk + 20) / ((Lv_enemy + 20) × max(0, 1 − 防御ダウン − 防御無視) + Lv_atk + 20)
ResMult      = 1 − (耐性 − 耐性貫通)        # 範囲 [0.1, 2.0] にクランプ
Vuln         = 1 + 被ダメージアップ
DmgReduction = Π(1 − 敵の被ダメ軽減)         # 靭性ありの敵は 0.9 を含む
BrokenMult   = 0.9（靭性あり） / 1.0（撃破状態）※ DmgReduction に統合し二重計上しない
Crit         = 期待値: 1 + min(CR,1) × CD / 確定: 1 + CD / なし: 1
```

- 計算過程を `DamageBreakdown`（各係数の値）として返し、右ペインの内訳表示に使う（FR-GUI-05）。
- 防御・耐性の上下限、レベル係数などの定数は `constants.json` に置き、出典コメントを付ける。

### 4.5 靭性・撃破

- 弱点属性の攻撃のみ靭性を削る（`toughness -= 削り値 × (1 + 靭性削り効率)`）。0になった瞬間に撃破。
- 撃破時: 撃破ダメージ、属性ごとのデバフ、行動遅延（基礎25%、量子・虚数は追加分あり）を付与。係数は `constants.json`。
- 撃破ダメージ: `属性係数 × レベル係数 × (0.5 + 最大靭性/40) × (1 + 撃破特効) × DefMult × ResMult × Vuln × DmgReduction`（M3）。
- 超撃破: `レベル係数 × (削り量/10) × (1 + 撃破特効) × 超撃破倍率 × (共通係数)`（M3）。
- 敵の次のターン開始時に撃破状態から回復し、靭性を最大値に戻す。

### 4.6 キャラ・装備の実装方式（engine/kits）

- **GenericKit**: JSON に倍率・参照ステータス・攻撃範囲（単体/拡散/全体）・靭性削り・EP回収・SPコストを書くだけで動く。MVPの大半はこれで構成する。
- **個別キット**: 固有挙動（繰り上げ、追加攻撃、追加ターン、SP上限拡張、召喚物）は `Kit` のサブクラスでイベントフックを実装する。

```python
class Kit(Protocol):
    def available_actions(self, s: BattleState, me: Unit) -> list[ActionChoice]: ...
    def perform(self, s: BattleState, me: Unit, choice: ActionChoice) -> None: ...
    def subscriptions(self) -> dict[EventType, Handler]: ...   # 天賦・軌跡・星魂
```

- 光円錐・遺物セット・環境バフ（記憶の乱流）も同じ `subscriptions()` 方式。条件なしの数値効果は JSON の `modifiers` だけで定義できる。
- キャラJSONの例:

```json
{
  "id": "sample_hunt_dps",
  "path": "hunt", "element": "quantum", "max_ep": 110,
  "actions": {
    "basic": {"scaling": [{"stat": "atk", "mult": [0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3]}],
               "target": "single", "toughness": 10, "ep": 20, "sp": 1},
    "skill": {"scaling": [{"stat": "atk", "mult_by_level": "skill_table"}],
               "target": "single", "toughness": 20, "ep": 30, "sp": -1},
    "ult":   {"scaling": [{"stat": "atk", "mult_by_level": "ult_table"}],
               "target": "single", "toughness": 30, "ep": 5}
  },
  "tables": {"skill_table": [], "ult_table": []},
  "hooks": null
}
```

### 4.7 敵行動モデル（engine/ai）

- MVP: 決定論モデル。各敵は「攻撃パターン列」（単体/拡散/全体、被弾時EP値）を順に使う。単体攻撃のターゲットは「ヘイト重み最大の生存味方」（同値は配置順）とし、期待値で被弾EPを配分する選択肢も用意する（`target_mode = "max_aggro" | "expected"`）。
- 味方のHPは MVP では減算のみ記録し、戦闘不能は扱わない（設定 `allow_ally_death = false`）。M3 で被ダメ計算と戦闘不能を扱う。
- ヘイト: 運命ごとの基礎値（データ化）× 挑発等の補正。M3 で確率モデルにする。

---

## 5. 外部API取り込み（server/services/importer）

### 5.1 アダプタ構成

```
fetch(uid, source) ──► MihomoAdapter ─┐
                       EnkaAdapter   ─┼─► BuildProfile[]（正規化モデル）──► storage
                       PresetLoader  ─┘
```

- `MihomoAdapter`: `GET https://api.mihomo.me/sr_info_parsed/{uid}?lang=jp`。`characters[]` から `attributes` + `additions` を合算して最終ステータスとし、`relics[].main_affix / sub_affix[]`、`light_cone`、`relic_sets`、`skill_trees`、`rank` を対応づける。
- `EnkaAdapter`: `GET https://enka.network/api/hsr/uid/{uid}`。`detailInfo.avatarDetailList[]` の ID（`avatarId`, `equipment.tid`, `relicList[].tid / mainAffixId / subAffixList`, `skillTreeList`）を、静的データ（StarRailRes 等から生成した `data/static/`）で解決し、ステータスを再計算する。`_flat.props` がある場合はそれを優先して使う。`ttl` 秒間はキャッシュから返す。
- 共通: `User-Agent: sabersimGUI/<version> (+https://github.com/Soroneru/sabersimGUI)`、タイムアウト10秒、同一UIDは60秒に1回まで、429/5xx は指数バックオフで最大2回再試行。エラーは `ImportError(code, message_ja)` に変換（400: UID形式不正、404: プレイヤー不在、424: ゲーム側メンテ、429: レート制限、5xx: API障害）。
- 生レスポンスも `user_data/cache/{source}/{uid}.json` に保存し、アダプタの回帰テスト用フィクスチャにできるようにする。
- スキーマは T2-01（2026-11-28）に実レスポンスを取得して確定した（§5.3）。実装は `app/hsrgui/fetch.py`（共通処理）・`adapters.py`（変換）・`profiles.py`（保存）。
- 実装上の決定: 正規化モデルは新しく作らず、sabersim の `enka_import.py` の取り込み形式（schema_version 2）に両アダプタとも揃えた。これで `enka_party.build_character_from_record` がそのままキャラを組める。Enka の変換は `enka_import.convert` を呼ぶだけ。キャラ名・属性・運命・最大EP・基礎値は StarRailRes（`user_data/cache/starrailres/`、7日で更新）から引く。

### 5.2 保存形式

UID 1回分の取得を1つのプロフィールとして保存する（キャラ単位ではなく取得単位。取り直すと別のプロフィールになり、古い結果と比べられる）。

| パス | 中身 |
|---|---|
| `user_data/profiles/{provider}-{uid}-{時刻}.json` | 取り込みデータ（schema v2）＋ `overrides`（キャラごとの手動補正 = `manual_delta`） |
| `user_data/profiles/{同上}.source.json` | 変換に使った入力（生の応答 + StarRailRes の部分集合）。API を叩き直さずに変換をやり直せる |
| `user_data/cache/{provider}/{uid}.json` | 最後に取った生の応答 |

パーティ（`PartyDef`）は `source="profile"`、`profile_id`、`members`（avatar_id、最大4、選んだ順が配置順）で参照する。Run の作成時に、選んだキャラの取り込みデータを `records` としてスナップショットに埋め込むので、後でプロフィールを消しても再生できる。

### 5.3 実レスポンスの項目表（T2-01）

フィクスチャ: `app/tests/fixtures/enka.json`・`mihomo_parsed.json`・`mihomo_raw.json`・`starrailres_subset.json`（UID・ニックネーム・署名・アイコンを伏せたもの）。

| 内容 | Enka `/api/hsr/uid/{uid}/` | Mihomo `sr_info_parsed/{uid}?lang=jp` | 取り込み形式（schema v2） |
|---|---|---|---|
| プレイヤー | `detailInfo.{uid,nickname,level}`、`ttl`（秒） | `player.{uid,nickname,level}` | `source.uid`、`player` |
| キャラの並び | `detailInfo.avatarDetailList[]`（サポート枠に `_assist`） | `characters[]` | `characters[]`（`position`） |
| キャラID・Lv・昇格・星魂 | `avatarId`・`level`・`promotion`・`rank` | `id`（文字列）・`level`・`promotion`・`rank` | `avatar_id`・`level`・`promotion`・`eidolon` |
| 名前・属性・運命・最大EP | 無し（StarRailRes で引く） | `name`・`element.id`・`path.id`（最大EPは無し） | StarRailRes の `name`・`tag`・`element`・`path`・`max_sp` |
| キャラ基礎値 | 無し | `attributes`（キャラ + 光円錐の合計） | StarRailRes の昇格データから計算 |
| 光円錐 | `equipment.{tid,rank,level,promotion}`、基礎値は `_flat.props`（`BaseHP` など） | `light_cone.{id,rank,level,promotion}`、基礎値は `light_cone.attributes`（`hp`/`atk`/`def`） | `light_cone.{tid,superimpose,base_stats}` |
| 遺物 | `relicList[].{tid,type,level,mainAffixId,subAffixList[{affixId,cnt,step}]}`、値は `_flat.props`（先頭がメイン） | `relics[].{id,type,set_id,main_affix{type,value},sub_affix[{type,value,count,step}]}` | `relics[]`、`substats_total`（メイン+サブの合計）、`relic_sets` |
| 軌跡 | `skillTreeList[{pointId,level}]` | `skill_trees[{id,level}]` | `skill_tree[{pointId,level}]` |
| 最終ステータス | 無し | `attributes` + `additions`（field ごとに足す） | `reference_stats`（Mihomo のみ。画面で見比べる用） |

- プロパティ名は両方ともゲーム内部名（`HPDelta`、`CriticalDamageBase` など）。Enka・Mihomo ともサブステータスは末尾の `Base` を落とすことがあり、`enka_import.normalize_property` で揃える。
- `sr_info`（Mihomo の生形式）は遺物の値が無く ID だけなので使わない（フィクスチャだけ保存）。
- 突き合わせ（テスト）: 8キャラ全員で、Enka と Mihomo から作った取り込みデータの厳選値・基礎値・光円錐基礎値が ±0.5% で一致。キットのある4キャラは、エンジンの最終ステータス（速度・攻撃力）が Mihomo のゲーム内の値と ±0.5% で一致。
- 最大EPを持たないキャラ（キャストリス）は StarRailRes の `max_sp` が null で、sabersim の代役キャラを組めない。取り込み画面では「使用不可」と表示し、選べないようにしている。

---

## 6. 探索エンジン（engine/search）

### 6.1 探索問題の定義

- 状態: `BattleState`（決定点で停止した状態）
- 行動: 決定点A（ULT_WINDOW）では「割り込む必殺技の集合と順序」、決定点B（DECIDE）では「通常 / スキル（＋ターゲット）」
- 遷移: 次の決定点まで、決定が不要な処理（敵ターン、追加攻撃など）を自動で進める（`advance_to_next_decision`）
- 終了: 全ウェーブ全滅（成功）、目標ラウンド超過（失敗）、`elapsed_av` 上限超過（失敗）
- コスト: 全滅時点の `elapsed_av`（最小化）

決定点Aの分岐数を抑えるため、割り込み候補は「EP満タンの味方の部分集合」だが、MVPでは「なし」「各キャラ単独」「満タン全員を既定順で」の最大 n+2 通りに制限する（既定順はキットの優先度。設定で全組合せに切替可能）。

### 6.2 ビームサーチ

```
beam = [initial_state]
while beam:
    children = []
    for s in beam:
        for a in legal_actions(s):
            c = advance_to_next_decision(apply(s, a))
            if c.cleared: record_solution(c); continue
            if prune(c): continue
            children.append(c)
    children = dedup(children)                    # 状態キーで同一視
    beam = top_k(children, key=score, k=beam_width)  # 時間同期は下記
return best_solutions(top=K, distinct=True)
```

- **時間同期**: 深さ（決定回数）ではなく `elapsed_av` を揃えて比較しないと、行動数が多いだけの状態が不当に評価される。そのため、ビームを「`elapsed_av` が小さい順に1ノードずつ展開する優先度付きキュー」とし、同じ AV バケット（例: 10 AV 幅）ごとに上位 `beam_width` だけ残す **AVバケット型ビームサーチ** にする。
- **評価関数 `score`**（小さいほど良い）:
  `f = elapsed_av + h`、`h = 残り敵総有効HP / 推定パーティDPAV`。
  `推定DPAV`（AVあたりダメージ）は、これまでの実績値と、キャラの1行動あたり期待ダメージ × 行動頻度から算出する。さらに、SP・EP・靭性の残量を小さな重みで加味する（同点を崩すため）。重みは `SearchConfig` で調整可能。
- **枝刈り**:
  - 目標ラウンド超過（FR-SRC-03）
  - 既知の最良解 `best_av` に対し `elapsed_av + 楽観的h ≥ best_av` のノード（楽観的h は最大DPAVで計算）
  - 支配関係: 同じ状態キーで `elapsed_av` が大きく、SP・EP・敵HP がすべて劣るノード
- **状態キー（dedup）**: (ウェーブ、各ユニットの av を 0.01 単位で丸めた値、HP を 1 単位で丸めた値、EP、靭性、バフID+残りターン、SP)。ハッシュして辞書で同一視する。
- **状態コピーの軽量化**: `Unit` は変更時のみコピー（copy-on-write）。行動ログは親ノードを指す連結リスト（`LogNode(parent, entry)`）にして、ノードごとの全ログ複製をなくす。
- **上位K件の多様性**: 解の決定列の先頭 N 手（既定: 最初のラウンド）が同一のものは同一ルートとみなし、代表1件のみ残す。
- **打ち切り**: `time_limit_s`、`max_expansions` に達したら、その時点の最良解を返す（結果に「打ち切り」フラグを付ける）。
- **並列化（M4）**: 初手の分岐ごとに `multiprocessing` でビームを分割し、最良解の上限 `best_av` をプロセス間で共有する。

### 6.3 SearchConfig

```python
@dataclass(frozen=True)
class SearchConfig:
    beam_width: int = 256
    bucket_av: float = 10.0
    max_expansions: int = 2_000_000
    time_limit_s: float = 30.0
    target_rounds: int | None = None
    crit_mode: Literal["expected", "always", "never"] = "expected"
    enemy_target_mode: Literal["max_aggro", "expected"] = "max_aggro"
    ally_target_policy: Literal["lowest_hp", "weakness_first", "search"] = "weakness_first"
    ult_window_mode: Literal["limited", "all_subsets"] = "limited"
    top_k: int = 3
    seed: int = 0
```

### 6.4 結果モデル

```python
@dataclass
class SearchResult:
    routes: list[Route]            # 上位K件
    stats: SearchStats             # 展開ノード数、時間、打ち切り有無
@dataclass
class Route:
    clear_av: float; rounds: int; sp_used: int
    decisions: list[Decision]      # リプレイ用（FR-SIM-16）
    timeline: list[TimelineEntry]  # GUI表示用
@dataclass
class TimelineEntry:
    av: float; round: int; actor_uid: int; action: ActionType; targets: list[int]
    damage: list[DamageBreakdown]
    sp_after: int; ep_after: dict[int, float]
    enemy_hp_after: dict[int, float]; enemy_toughness_after: dict[int, float]
    events: list[str]              # 「撃破」「繰り上げ+100%」など
    sp_delta: int                  # SPバッジ表示用（+1 / −1 / 0）
    buffs: dict[int, list[BuffView]]   # インスペクタ用: ユニットごとのバフ/デバフと残りターン
    av_table: list[AvRow]          # インスペクタ用: 行動直後の全ユニットの残りAV・速度・次の行動順
```

`Route.decisions` を `replay()` に渡すと同じ `timeline` が再生成される（決定性テストに使う）。

---

## 7. サーバAPI（server）

| メソッド | パス | 説明 |
|---|---|---|
| POST | `/api/profiles/fetch` | `{uid, source}` で外部APIから取得し保存 → `BuildProfile[]` |
| GET | `/api/profiles` / `/api/profiles/{uid}` | 保存済みプロファイル一覧・詳細 |
| PATCH | `/api/profiles/{uid}/{char}` | 手動補正 `manual_delta` の更新 |
| POST | `/api/profiles/import` | プリセットJSONの取り込み |
| GET/POST/PUT/DELETE | `/api/presets/enemies` | 敵プリセットのCRUD |
| GET/PUT | `/api/problems` | 問題定義（パーティ・敵編成・ステージ）の取得・保存（部分更新は PATCH） |
| GET/POST/PUT/DELETE | `/api/solvers` | ソルバー設定のCRUD |
| POST | `/api/runs` | `{solver_id}` → `{run_id}`。スナップショットを作ってバックグラウンドで探索開始 |
| GET | `/api/runs` | 実行履歴一覧（Run ID・要約・達成AV・状態。ツリー表示用の軽量形式） |
| GET | `/api/runs/{run_id}` | Run の詳細（`SearchResult` を含む） |
| GET | `/api/runs/{run_id}/events` | SSE: 進捗（展開ノード数、現在の最良AV、経過時間）とログ行、完了通知 |
| DELETE | `/api/runs/{run_id}/job` | 実行中の探索を停止（結果は打ち切りとして保存） |
| DELETE | `/api/runs/{run_id}` | 履歴から削除 |
| GET | `/api/runs/compare?ids=a,b` | 2つ以上の Run の指標差分とスナップショット差分 |
| POST | `/api/simulate` | `{scenario, decisions}` → リプレイ結果（`Route`） |

- 探索は CPU を占有するため、`ProcessPoolExecutor`（ワーカー1〜2）で実行し、イベントループを塞がない。進捗はキューで受け取り SSE に流す。
- 待ち受けは `127.0.0.1` のみ（NFR-10）。

---

## 8. GUI設計（web）— IDE型 4エリア構成

### 8.1 画面レイアウト

```
┌────────────────────┬──────────────────────────────────────────┬────────────────────┐
│ 左: ツリー          │ 中央: コンテキストビュー（タブ）                 │ 右: インスペクタ      │
│ ▼ 問題定義 (Problem) │ [R-0007 結果]×  [キャラA]×  [Solver: 3R速攻]×  │ ステップ #12         │
│   ▼ 味方パーティ     │ ────────────────────────────────────────── │ キャラA  戦闘スキル   │
│      キャラA ●       │  R-0007  クリア 287.5 AV / 2R / SP 4  候補:#1▼ │ 対象: 敵2  [量][SP−1] │
│      キャラB         │  ┊R0              ┊R1          ┊W2           │ ── 与ダメージ内訳 ── │
│   ▼ 敵編成           │ A ●──────■────────★──●───────────────        │ Base     3,210       │
│      Wave1 / Wave2   │ B ──●─────────●──────────●───────            │ ×与ダメ  1.62        │
│   ステージ環境バフ   │ 敵 ────◆──────────◆──────────                 │ ×防御    0.50 …      │
│ ▼ ソルバー設定       │ SP ▮▮▮▯▯ 推移グラフ ／ EP 推移グラフ           │ ── バフ（残ターン）── │
│   3R速攻（Beam256）  │ 敵HP・靭性 推移                              │ 攻撃力+30%  (2)      │
│ ▼ 求解結果 (Results) │                                              │ ── 行動値テーブル ── │
│   R-0007 Beam256 287.5│                                              │ B   12.3  SPD 134    │
│   R-0006 Beam128 299.9│                                              │ 敵1 40.0  SPD 100 …  │
├────────────────────┴──────────────────────────────────────────┴────────────────────┤
│ 下: コンソール ▾  [▶ 探索実行] [■ 停止]  展開 412,330 ノード  最良 287.5 AV  経過 6.2s       │
│ 23:41:02 INFO  改善解: 301.2 AV → 287.5 AV                        [INFO▼] [クリア]   │
└────────────────────────────────────────────────────────────────────────────────────┘
```

- 分割は `react-resizable-panels` を入れ子で使う（水平: 左/中央/右、垂直: 上段/下部コンソール）。サイズと折りたたみ状態は `localStorage` に保存して復元する（FR-GUI-01）。
- 既定サイズ: 左 18%、右 22%、下部 20%（折りたたみ時はヘッダ1行のみ）。

### 8.2 左ペイン（ツリー）

- `react-arborist` で3ルートを固定表示。ノード種別ごとにアイコンと右クリックメニュー（追加・複製・名前変更・削除）を持つ。
- ノードID は `problem/party/{id}/{char}`、`problem/enemy/{id}/wave/{n}`、`problem/stage/{id}`、`solver/{id}`、`run/{run_id}` の形式とし、中央のタブキーにもそのまま使う。
- `求解結果` の各行: `R-0007  Beam w=256 / 期待値   287.5 AV`。実行中はスピナー、失敗は赤、打ち切りは黄色のマーク。↑↓キーで選択を移すと中央が即座に切り替わる（FR-GUI-55。結果はクライアントにキャッシュ）。
- 2つのRunを Ctrl+クリックで選ぶと「比較」タブを開ける（FR-GUI-28）。

### 8.3 中央ペイン（コンテキストビュー）

ノード種別 → ビューの対応:

| 選択ノード | ビュー | 主な内容 |
|---|---|---|
| `problem/party/*` | `PartyView` / `CharacterEditor` | 配置順の並べ替え、ステータス編集フォーム（元値・補正値・補正後、差分は色付き）、遺物・光円錐・軌跡・星魂、初期AVプレビュー（M2） |
| `problem/party`（インポート） | `ImportView` | UID入力 → 取得 → ショーケース一覧 → パーティへ追加（M2） |
| `problem/enemy/*` | `EnemyLineupView` | Wave別の敵テーブル（HP・速度・Lv・弱点バッジ・靭性・耐性）、プリセットから追加 |
| `problem/stage/*` | `StageView` | 環境バフ（条件 + 効果）の編集（M3） |
| `solver/*` | `SolverView` | 問題の紐付け（パーティ・敵編成・ステージのセレクタ）、アルゴリズム、パラメータフォーム、「探索実行」ボタン |
| `run/*` | `RunView` | タイムライン、SP/EP推移グラフ、敵HP・靭性推移、候補ルート切替 |
| 比較 | `CompareView` | 指標の差分表、条件差分、タイムラインの上下並列表示 |

**RunView のタイムライン**
- 横軸 = 経過AV（スクロール・ズーム可）、レーン = 味方4 + 敵（Waveごと）。マーカー形状と色で行動種別を表す（通常=灰●、スキル=青■、必殺技=金★、追加攻撃=紫▲、敵=赤◆）。
- ラウンド区切り（150, 250, 350…）を破線、Wave切替を実線で描く。
- マーカーの上に SP バッジ（`+1` 緑 / `−1` 橙）を小さく表示。マーカーをクリックすると「選択ステップ」が更新され、右インスペクタに反映される。
- 下段に uPlot で SP 推移（階段グラフ）と各キャラEP推移（折れ線、EP満タンのラインを表示）、敵HP・靭性推移を、タイムラインと横軸を同期させて表示する。
- 描画は SVG を自作（D3 は軸スケール計算のみ使用）。数百行動程度なので仮想化は不要。

**即時反映（FR-GUI-53）**: フォームの変更はストアに即反映し、300ms のデバウンスで `PATCH /api/problems` に自動保存する。直前50件の変更は履歴に積み、Ctrl+Z で戻せる（M2）。

### 8.4 右ペイン（インスペクタ）

- 選択ステップの `TimelineEntry` を表示: 行動者・行動種別・対象、`DamageBreakdown`（係数ごとの乗算過程を表形式）、`buffs`（ユニットごとのバフ/デバフと残りターン）、敵の残りHP・靭性バー、SP・EP、`av_table`（全ユニットの残りAV・速度・次の行動順）。
- ← → キーで前後ステップへ移動（M2）。中央が Run 以外のときは、選択中項目の補足（最終ステータス、初期AV、パラメータ説明）を表示する（M2）。

### 8.5 下部パネル（実行＆ログコンソール）

- 左に操作ボタン（▶ 探索実行 = 現在選択中の SolverConfig、■ 停止）、中央に進捗（展開ノード数、現在の最良AV、経過時間、時間上限までの残り）、右にログのレベル絞り込みとクリア。
- 進捗とログは `GET /api/runs/{id}/events`（SSE）で受信。進捗は 200ms 間隔に間引いて送る。ログは最大1万行のリングバッファ。
- 実行開始時に `求解結果` ツリーへ `running` 状態の Run を即追加し、完了時に達成AVへ置き換える。

### 8.6 デザイントークン（ダークテーマ）

| 用途 | 色（目安） |
|---|---|
| 背景 / パネル / 境界線 | `#1e1f22` / `#2b2d31` / `#3a3c42` |
| 本文 / 補助テキスト | `#e3e5e8` / `#a0a4ab` |
| アクセント（選択・フォーカス） | `#5b8def` |
| 属性: 物理 / 炎 / 氷 / 雷 / 風 / 量子 / 虚数 | `#c9ccd1` / `#f0643c` / `#5cc8f0` / `#b77cf2` / `#4fd1a5` / `#7b74e8` / `#f2c94c` |
| SP 増加 / 消費 / 変化なし | `#4caf7a` / `#f0a040` / `#6b6f76` |
| 行動種別: 通常 / スキル / 必殺技 / 追加攻撃 / 敵 | `#8a8f98` / `#5b8def` / `#f2c94c` / `#b77cf2` / `#e05555` |

- 属性バッジは「色 + 頭文字（物・炎・氷・雷・風・量・虚）」で、色覚に頼らず判別できるようにする。
- 色は Tailwind のテーマ変数（CSS変数）として一元管理し、将来のライトテーマ追加に備える。

### 8.7 状態管理

- Zustand ストアをスライスに分ける:
  - `layout`: パネルサイズ・折りたたみ・開いているタブ・アクティブタブ
  - `workspace`: `problem`, `solvers`（編集中の値。自動保存の対象）
  - `runs`: 履歴一覧、Run詳細のキャッシュ（`run_id` → `SearchResult`）、比較対象
  - `selection`: 選択ツリーノード、選択候補ルート、選択ステップ
  - `console`: 進捗、ログのリングバッファ、フィルタ
- サーバ通信は TanStack Query（Run詳細は不変なので `staleTime: Infinity` でキャッシュし、切替を即時にする）、探索進捗は `EventSource`。

---

## 9. テスト戦略

| レベル | 対象 | 方法 |
|---|---|---|
| 単体 | `core/timeline` | 手計算表（スプレッドシートからCSV化）とのゴールデン比較。速度変化・繰り上げ・遅延・同値順序・ラウンド境界 |
| 単体 | `core/resources` | SP上下限、スキル不可条件、EP×ER、上限切り捨て |
| 単体 | `core/damage` | 既知の実測値（コミュニティ検証値）との一致（許容誤差0.5%） |
| 性質 | タイムライン | `hypothesis`: 任意の速度列で (1) `elapsed_av` は単調増加、(2) 1ラウンド中の行動回数 ≒ 速度比、(3) 繰り上げ後の av ≥ 0 |
| 性質 | 探索 | ビーム幅を増やしても最良AVが悪化しない。小規模ケースで全探索の最適解と一致する |
| 決定性 | replay | `search → decisions → replay` の結果が完全一致 |
| 結合 | server | FastAPI TestClient。外部APIは保存済みフィクスチャで差し替え（`respx`） |
| UI | web | Vitest（コンポーネント: ツリー、タイムライン、インスペクタ、ストア）、Playwright（主要フロー: 問題定義→探索実行→Run切替→ステップ選択、M4） |
| 性能 | search | ベンチマークシナリオ3種で時間を計測し、CIで退行を検出（`pytest-benchmark`） |

---

## 10. 主要な設計判断の記録（ADR要約）

| # | 判断 | 理由 |
|---|---|---|
| ADR-1 | Python + FastAPI + React/TS | §1.2。式の試行錯誤の速さを優先し、性能は設計とホットパス移植の余地で担保 |
| ADR-2 | エンジンはイベントバス + フック方式 | キャラ追加でエンジン本体を変えないため（NFR-06） |
| ADR-3 | 必殺技の割り込みは「各ターン直前」の決定点のみ | 結果に影響する割り込みタイミングを網羅しつつ、分岐を最小化 |
| ADR-4 | AVバケット型ビームサーチ + 下界による枝刈り | 深さ同期のビームだと行動数の多い状態が有利に見える問題を避ける |
| ADR-5 | MVPは期待値の決定論モデル | 探索を決定的にし、再現・テストを容易にする。確率はM4でモンテカルロ評価 |
| ADR-6 | Mihomo を第一候補、Enka を代替 | Mihomo は整形済みの最終ステータスを返し、MVP後すぐ使える。Enka は静的データ整備後に精度の高い再計算が可能 |
| ADR-7 | 計算定数・倍率はすべてデータファイル化 | ゲーム更新と式の修正にコード変更なしで追従 |
| ADR-8 | GUIはIDE型4エリア（ツリー / コンテキストビュー / インスペクタ / コンソール） | ユーザー指定。問題定義・ソルバー設定・求解結果を分けることで、条件を少しずつ変えた Run を積み上げて比較する使い方に合う |
| ADR-9 | Run は実行時点の条件のスナップショットを保持 | 後から条件を編集しても過去の結果と比較条件が崩れないため |
