# SPEC — 戦闘モデル・層構成・探索規約・研究の結論

崩壊：スターレイルの戦闘シミュレータ `sabersim` の仕様の入口文書。
使い方と実行方法は [README.md](README.md) にある。

- 版：コードと設計資料は **v43**（`docs/ARCHITECTURE.md` の宣言）。v43 以降に足した Enka 取り込み（`enka_import.py`・`enka_party.py`）と実験 exp48〜exp76 は ARCHITECTURE に未反映（S-10）。
- UID は `<UID>` と書く。実値はこの文書にもリポジトリ文書にも書かない。
- `docs/` 内のパスは `sabersim/` からの相対。アーカイブ先は `../_archive/2026-11-27_inventory/` から始まる（`sabersim/` の親フォルダにある `_archive/` 配下）。
- 事実は 2026-11-27 時点のコードと照合した。照合できなかった点は S-10.3 に挙げた。

---

## S-0. この文書の位置づけ

SPEC.md は入口で、規約の正本は別にある。

| 知りたいこと | 正本 |
|---|---|
| 層構成・命名・フック・ログ列・不変条件・新キャラ追加手順 | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)（§1〜§13。`check_architecture.py` が読む） |
| 一般理論（定義・定理・観測・仮説の区別） | [docs/COMBAT_THEORY.md](docs/COMBAT_THEORY.md) |
| この編成での実測と、探索の課題との対応 | [docs/MODEL.md](docs/MODEL.md) |
| 探索アルゴリズムの書き方 | [docs/ALGORITHM_INTERFACE.md](docs/ALGORITHM_INTERFACE.md) |
| 0行動値の閉包（burst closure）の仕様 | [docs/BURST_CLOSURE.md](docs/BURST_CLOSURE.md) |
| 必殺技の発動順 | [docs/ULTIMATE_ORDER.md](docs/ULTIMATE_ORDER.md) |
| キャラ・光円錐・遺物・オーナメントの個別仕様 | [docs/content/README.md](docs/content/README.md) |
| 探索研究の結論 | 本書 S-4（本文は `../_archive/2026-11-27_inventory/sabersim/docs/` と `../_archive/solver_docs/`） |

読む順序の推奨：README.md → 本書 → `docs/COMBAT_THEORY.md` → `docs/ARCHITECTURE.md` → `docs/ALGORITHM_INTERFACE.md`。
キャラ固有の内容は ARCHITECTURE に書かない。キャラの文書（`docs/content/`）に置く。

---

## S-1. 戦闘モデル

出典：`docs/COMBAT_THEORY.md` 第0章〜第6章、`docs/MODEL.md` 第1部、`docs/ARCHITECTURE.md` §7・§10、`core/entities.py`、`core/energy.py`。
COMBAT_THEORY は各主張に〔実装〕〔観測〕〔仮説〕などの区別を付けている。本書は要点だけを載せ、証明と反例は原典を見る。

### S-1.1 行動値（AP）

- 各ユニットは行動点 AP を持ち、速度ぶんだけ時間に比例して増える。AP が `AP_THRESHOLD = 10000`（`core/entities.py`）に達すると手番が来る。基礎行動値は `10000 / 速度`。
- 手番を取ると AP から 10000 を引く。
- **速度は進行の傾きにだけ現れ、AP の値そのものには現れない。** 速度バフは傾きを変えるだけで、AP を書き換えない（MODEL 1-2、COMBAT_THEORY 定理1.1）。
- AP を変える操作は4種類に限られる（COMBAT_THEORY 公理1）：進行（`ap += 速度×Δt`、唯一の連続変化）、消費（手番で `ap -= 10000`）、代入（即行動 `ap = 10000`、初期化 `ap = 0`）、加減（前倒し `min(10000, ap + 10000×割合)`、遅延 `ap − 10000×割合`）。MODEL 1-1 は v29 時点で書き換え箇所を7つと数えている。キットは `immediate_action` / `advance_action` / `delay_action` を呼ぶだけで、`characters/` と `gear/` は AP を直接触らない。
- **遅延は下限を持たない。AP は負になりうる**（COMBAT_THEORY 公理1、`test_action_order.py` の「負のAPと遅延」）。MODEL 1-1 の遅延の式 `max(0, …)` は v29 時点の記述で、v41 で0下限を撤廃した後の現行とは異なる。
- 前倒し・遅延は速度に依存しない定数（基礎行動値ベース）。前倒しには飽和（上限 10000）があり、`A ≥ 10000` の前倒しは結果が同じ。
- 前倒しが飽和すると、そのユニットは「同じ瞬間にもう一度行動できる」。飽和は新しい時刻を作らない。

### S-1.2 位相と格子

- 速度が一定で、前倒しが飽和せず、途中の AP 代入が無ければ、手番時刻は公差 `10000/速度` の等差数列（格子）になる（COMBAT_THEORY 定理2.1）。
- 位相を他のユニットへ写す操作（セイバーの即行動など）や `ap = 0` の代入が入ると格子は崩れる。MODEL は、地平160AVの実測で手番163件のうち127件が格子から外れたと記録している（v29）。
- 速度が2種類混ざると時刻が通約不能になり、列挙が発散する（COMBAT_THEORY 3.1、MODEL 3-3）。
- 行動値0の行動（必殺技・追加攻撃）は現在時刻を進めない。

### S-1.3 EP（必殺技の資源）

- EP は AP に連続量として効かない。**必殺技が撃てるかどうかの門**として働く（MODEL 4-3）。
- 基本の増加（`core/energy.py` の `BASE_EP_GAIN`）：通常攻撃・強化通常 +20、スキル +30、必殺技 +5、被弾 +5、敵撃破 +10。いずれも回復効率を掛ける（`gain = 通常EP × 回復効率 + 特殊EP`、基本表の特殊EPは全て0）。敵撃破の +10 は仮値で、コードのコメントは「実際は5〜15」と書く。キャラごとに `energy_gain` で上書きできる。
- 表の外の付与（フォフォ必殺技の全体EP、炉心共鳴、セイバーE6、光円錐、トリビーの小石、刃の天賦）は配布元と対象を取り違えやすい。取り違えた実装ミスが3回起きている（MODEL 4-2）。付与元は各キャラの `docs/content/characters/*.md` が正本。
- 既知の最適解では、EP は「稼ぐ」より「満タンで保持する」ことが効く（MODEL 4-4）。

### S-1.4 ダメージ

- ダメージは乗算因子に分解できる（会心・与ダメ・防御・耐性・被ダメ・撃破）。ログの `dmg_coeffs` 列がその内訳を持つ（`core/damage.py`）。
- 参照ステータスはキャラごとに違う（攻撃力・最大HP・防御力）。全員を同じステータスで正規化すると分解が壊れる（COMBAT_THEORY 5.2）。
- 探索で観測した因子の最大値は上限の証明ではない（COMBAT_THEORY 5.3）。
- 弱点撃破によるダメージは未実装（S-7）。

### S-1.5 ターン状態機械

出典：COMBAT_THEORY 0.1・0.2、ARCHITECTURE §4「ターン状態機械」。

- 戦闘中の演算は、必ずいずれか1つのターン（システム・味方・敵・カウントダウン）に属する。ターンの間で行うのは、次のターンまでの時間を求めて各ユニットの AP を進めることだけ。
- 味方のターン：開始 → 開始時バフ減算 → ターン開始フック → **行動前の必殺技** → 本行動 → [追加攻撃 → 必殺技] を可能な限り反復 → 終了時バフ減算 → 終了。
- 敵のターン：開始 → 開始時バフ減算 → 敵の本行動 → [追加攻撃 → 必殺技] を反復 → 終了時バフ減算 → 終了。敵のターンには行動前の必殺技窓がない。
- システムターン（戦闘開始直後、ウェーブ境界など）は本行動を持たず、追加攻撃と必殺技だけを解決する。
- バフの減算は、減算主体のターンの開始時または終了時にだけ行う。必殺技・追加攻撃は独立したターンを作らないので、それ自体では減算を起こさない。
- 行動の途中（全体攻撃やバウンドの途中）には別行動が割り込まない。必殺技と追加攻撃は、主行動が閉じた後にターンランナーが開く反応位相で解決する。

### S-1.6 戦闘開始シーケンス

出典：ARCHITECTURE §7。順序に意味がある。

1. 全ユニットの AP を 0 にする。
2. 初期 EP を `最大EP × initial_energy_ratio`（`run_simulation` の引数、既定 0.5）まで引き上げる。直接代入で、回復効率は掛けず、EP変化フックも発火しない。既にそれ以上のキャラは下げない。
3. `on_battle_start`（キャラ固有の戦闘開始処理）。
4. `on_technique`（`use_technique=True` のキャラだけ）。
5. `battle_started = True` にして、システムターンの反応位相で、EP満タンの味方の必殺技を判定する。手順5より前は反応解決が何もしない。

### S-1.7 決着の構造

- 決着は短い窓に集中する。同一時刻に多数の決定点が並ぶ（COMBAT_THEORY 6.3、MODEL 6-1）。**「同一時刻の決定は等価」とみなす縮約は成り立たない。** 順序が結果を変える（否定された算法 N-08）。
- 累積ダメージは階段関数。線形上界は、即時に可能なバーストを切片で覆わなければ許容的でない（COMBAT_THEORY 6.2）。
- 敵ターンの内部で最後の敵を倒す経路は、そのターン内の反応窓の必殺・追撃である。敵手番と同じ数値 AV という理由だけで、必殺・追撃のトリガーを必要条件にしてはならない（COMBAT_THEORY 6.9）。

### S-1.8 シナリオ設定の意図

出典：ARCHITECTURE §10。値は実装（`hsr_sim.py`、`regression.py`）に合わせて書き直した（X-04・X-15、S-10.2）。

- 敵の HP は有限にする。HP が実質無限だと、被ダメージと回復の線形なレースになり、生死が二択になって耐久の差が出る窓が無くなる。
- 敵の攻撃は固定ダメージ `flat_damage`。計算式が未実装なので窓が狭い。
- `hsr_sim.py` の敵：HP 100,000,000 × 3体、速度 158、`flat_damage=2500`、靭性 300、弱点は風・炎。
- `regression.py` の `build_enemies` の既定は `flat_damage=400`。**変えない**（既存ケースの指紋が動かなくなる）。耐久を見る「耐久」ケースだけが HP 1,200,000 × 3体、`flat_damage=800` に上げてある。このケースの味方の最低 HP は 13.75%（2026-11-27 に実行して測った。`regression.py` のコメントの「約14%」と一致）。
- 耐久を目的関数に入れない理由：全滅すると出力が止まり、勝利が構造的に不可能になる。順位付けが勝利を非勝利より上に置くので、耐久は自動的に罰せられる（S-3.5）。

---

## S-2. 層構成と依存規約

出典：ARCHITECTURE §1・§2・§3・§5・§6、`check_architecture.py`。

### S-2.1 4層

```
実行スクリプト   hsr_sim.py / plan_search.py / bench.py / budget_search.py / fingerprint_beam.py
                 enka_import.py / regression.py / check_architecture.py / tests/test_*.py
      ↓
分析層 analysis/      1戦闘の結果を比較用のスカラーに畳む。core/ しか import しない
      ↓
コンテンツ層 characters/  gear/     キット・遺物・光円錐・厳選値
      ↓
エンジン層 core/      ターン進行・ダメージ・バフ・EP・ログ
```

**依存は上から下へ一方向。** `core/` は `characters/`・`gear/`・`analysis/` を import しない。特定のキャラ名や遺物名が `core/` に現れたら設計が壊れている。`characters/*_kit.py` は `gear.light_cones` を import してよいが、`gear/` は `characters/` を import しない。

窓口：外から import するのは `core/engine.py`、`gear/__init__.py`、`analysis/__init__.py` だけ。キットがエンジンを触る唯一の窓口は `BattleContext`（`core/context.py`）。

### S-2.2 ファイルの責務（現在残っているもの）

| 層 | ファイル | 責務 |
|---|---|---|
| core | `entities.py` | データ構造（`Buff`・`Character`・`Enemy`・`Party`・`Countdown`・`AttackResult`）、フック収集、バフの時間経過 |
| core | `stats.py` | `Stats`・`EnemyStats`・`StatSources`、レイヤー合計、バフ合成。実行時間の大半がここ |
| core | `damage.py` | ダメージ式と内訳の報告 |
| core | `energy.py` | EP の獲得と付与 |
| core | `rng.py` | 乱数ストリームと会心モード、`SimSettings` |
| core | `policies.py` | 既定の行動方針と必殺技発動方針、`ScriptedPlan`、台本探索用の `Plan` |
| core | `context.py` | `BattleContext` |
| core | `simulation.py` | ターンループ、ウェーブ管理、`LOG_FIELDS`、`BattleResult` |
| core | `engine.py` | 上記の再公開窓口 |
| characters | `common.py`、`*_kit.py`（saber・tribbie・huohuo・mortenax_blade の4体）、`saber_variants.py`、`plan_options.py` | 組み立て手順、キット、比較用の方針、台本探索の合法手の表 |
| gear | `relic_sets.py`、`effects/`、`light_cones.py`、`substats.py`、`data/` | 遺物・オーナメント、状態を持つセット効果、光円錐、厳選値のローダとデータ |
| analysis | `metrics.py`、`closure.py` | 指標と `rank_key`、0行動値の閉包 |

### S-2.3 触ってよい場所・慎重に・触らない場所

要点だけ。詳細と理由は ARCHITECTURE §3。

- 足してよい：新キャラ（`characters/<名前>_kit.py` と `characters/__init__.py` の1行）、遺物・オーナメント・光円錐、厳選値のパターン（`relic_stats.json` の `builds`。コードは触らない）、回帰ケース（`regression.py` の `CASES`）、探索対象キャラ（`plan_options.py` の `LEGAL_OPTIONS` に1行）。
- 慎重に：`core/damage.py` の式（全キャラの数値が動く）、`core/context.py` の既存メソッドのシグネチャ、`LOG_FIELDS` の列追加（`simulation.LOG_FIELDS` と `context.reserve_row` の両方）、`analysis.rank_key` の順序（枝刈りの成立条件を確かめ直す）。
- 触らない（過去に事故が起きた箇所）：行動中の必殺技・追加攻撃は行動が閉じるまで実行しない／反応窓はターンランナーだけが開く／EP を動かすときは `ctx` を渡す／複数対象のループは毎回生存を確かめる／`begin_action` と `record_action` は対で呼ぶ／`deal_damage` の `attacker=` は必ず渡す／`core/` からコンテンツ層を import しない。

### S-2.4 不変条件（ARCHITECTURE §6、11項目）

1. `core/` はコンテンツ層と分析層を import しない。
2. `begin_action` と `record_action` は対で呼ぶ。
3. `deal_damage` には常に `attacker=` を渡す（付加・確定ダメージは引き金になった攻撃の攻撃者）。
4. ボーナス SP の付与は、その行動自身の消費より後。
5. ログは観測専用。`ctx.rows` を読んで挙動を決めない。
6. `LOG_FIELDS` と `reserve_row` のキーは一致する。
7. 同じ効果は1つの `Buff`。`name` の前置き一致で消さない。
8. 回帰は決定的（同じ入力で同じログ）。
9. 反応窓はターンランナーだけが開く。
10. `analysis/` は `core/` しか import しない。
11. `Stats` のフィールドに代入しない。`StatSources` の凍結を外さない。

### S-2.5 新キャラ追加手順（ARCHITECTURE §5）

1. `characters/新キャラ_kit.py` を作る（HP参照なら `tribbie_kit.py`、攻撃力参照なら `saber_kit.py` が雛形）。
2. 倍率・削靭値・星魂の定数を先に並べる。
3. 行動関数（`basic` / `skill` / `ultimate`）を書く。ダメージは `ctx.compute_damage(...)` → `ctx.deal_damage(..., attacker=actor)`。戻り値は `(targets, damages)`。
4. フックと行動方針、ファクトリ（引数順は ARCHITECTURE §4）を書く。
5. `characters/__init__.py` に import と `__all__` を追加する。
6. `regression.py` の `CASES` にそのキャラを含む編成を足す。
7. 検証手順（README の「検証」）を通す。`docs/content/characters/` に仕様書を足し、`docs/content/README.md` の索引に登録する（S-9）。

エンジンには触れない。触る必要が出たら、`BattleContext` に汎用メソッドが足りていないというサイン。

### S-2.6 `check_architecture.py` が読む記述

`check_architecture.py` は `docs/ARCHITECTURE.md` を1回読み、13項目を検査する。ドキュメントを実際に使う検査は5つ：フック名の一覧（§4 の表の行頭 `` | `on_xxx` | ``）、ステータスのレイヤー順（`character → traces → light_cone → relics → ornament → substats`）、乱数ストリームの一覧（`STREAM_*` をバッククォート付きで）、Buff のフィールド（`name`・`duration`・`stacks`・`stats`・`tick_timing`・`owner`）、コンテンツ仕様の索引（`docs/content/README.md` と各ファイルの見出し）。**これらの節・表・索引は文字を変えない。** 文書を動かしたら `check_architecture.py` の `DOC` も直す。

---

## S-3. 探索アルゴリズムの入出力規約

出典：`docs/ALGORITHM_INTERFACE.md`、ARCHITECTURE §11・§12、`docs/BURST_CLOSURE.md`、`plan_search.py`、`bench.py`。

### S-3.1 共通の形

```python
def run(scenario, budget, params) -> Outcome
```

| | 意味 |
|---|---|
| `scenario` | `bench.Scenario`。敵の仕様。`scenario.install()` で据える |
| `budget` | `bench.BattleBudget`。**戦闘回数が唯一の資源** |
| `params` | 算法固有の設定（幅・予算T・組の作り方など） |
| 戻り値 | `bench.Outcome(best_av, battles, script, meta)`。`best_av` は見つけた最良の決着AV（無ければ `None`） |

### S-3.2 規約は3つ

1. **戦闘は必ず `budget` を通す。** `budget.take()` で1回分を確保してから戦闘を回す。自前で回すと戦闘数が数えられず比較が壊れる。壁時計ではなく戦闘数が正準の指標。
2. **途中で止められること。** 上限で `BattleBudget.OutOfBattles` が飛ぶので、自分で捕まえてその時点の最良を返す。
3. **`best_av` は再生して確認できる値。** 下界・推定値・閉包の見積もりを返さない。

登録：`bench.register("mine/v1", runner, {"width": 64}, "説明")`。既存の行は消さない（否定された算法も記録として残す）。現在の登録名は `scoreA`・`scoreB`・`beam/fingerprint`・`budget/ep`・`budget/fingerprint`・`budget/iterative`・`chokudai/*`（7種）・`solve/*`（5種）の18個。シナリオ台帳は `4.5M×3`・`8M単体`・`1.2M×2×2波`・`30M単体`・`900k×3`・`3M×3×2波` の6個（`bench.py --list` で確認できる）。

### S-3.3 やってはいけないこと

- 既知の最適解を参照する（算法本体に入れない。パラメータ経由の裏口にも注意）。
- シナリオ固有の定数（例：`63.2911`、`41.38`）を算法に書く。予算Tのように外から与える。
- 敵の形を二重に持つ。シナリオ仕様が持つのは HP とウェーブの形だけ。速度・靭性・弱点・`flat_damage` は `hsr_sim.build_enemies` が1箇所で持つ。
- 平均で算法を選ぶ。表は「勝敗が入れ替わる行」を探すためのもの。
- 保留組（`Scenario.held_out=True`）を調整に使う。一度回したら保留組ではなくなる。

### S-3.4 同値な書き換えの判定

同じシナリオ・同じ戦闘上限・同じ `params` で `best_av` が一致すること（必要）、`script` も一致すること（十分に近い）。`script` が違って `best_av` が同じなら別解。`regression.py` の指紋はエンジンの挙動を見るもので、算法の同値性は見ない。両方を通す。

### S-3.5 台本探索の機構

- **台本（script）が成果物。** 汎化するルールは作らず、その敵を最速で倒す手順そのものを探す。
- **決定点インデックス方式。** 1つの `core.policies.Plan` をパーティ全員で共有し、方針が呼ばれた回数を「戦闘全体で何番目の判断か」とする。台本はその番号順の選択列。行動なら文字列、必殺技の発動順なら名前か `None`（S-5）。台本を使い切った先は `KIT_DEFAULT`（そのキャラ本来の方針）。空の台本はキット既定と完全一致する。
- **合法手はコンテンツ層が持つ。** `characters/plan_options.py` が `Character.name` をキーに合法手を返す。新しいキャラを探索の対象にするときはここに1行足す。足し忘れると汎用規則に落ち、例外なしに不正な手が候補に入る。台本に選べない手があれば `IllegalPlanChoice`。
- **下界による枝刈り。** 経過行動値は単調非減少なので、台本 P の決定点 `len(P)` が求められた時点の経過AVは、P をどう延長しても決着AVの下界になる。暫定解の撃破AV以上なら部分木ごと切る。
- **暫定解は無料で得られる。** 各候補は「台本で固定した前半 + キット既定」の1戦闘で評価するので、勝てばそれ自体が完成した台本。
- **最適性の保証。** 幅や他の上限で打ち切らず探索が閉じて勝利したときだけ、この構成・シナリオ・合法手・固定乱数のもとで、表示精度0.1 AV で最小。生の時刻の最小は保証しない。上限で切った場合は出力にその旨が出る。
- **スコア（`--score`）。** `av`（既定）：節点の値は1戦闘の撃破AV。`burst`（スコアB）：加えて、行動値を進めずに撃てる必殺技の並べ方を総当たり（`analysis/closure.py`）し、最良の葉の撃破AVを節点の値にする。下界は変えないので保証は同じ。比較は秒でなく戦闘数で行う。
- **並列評価。** `ProcessPoolExecutor` の `initializer` を省かない。spawn（Windows の既定）の子はモジュールを再 import するので、シナリオ・編成・スコアの差し替えを失い、例外なしに既定で走る。
- **検証（`plan_search.py --verify`、5項目）。** (1) `Plan` 無しと空の台本が完全一致、(2) 既定方針の選択を台本に書き起こしても一致、(3) 選べない手は例外、(4) 各決定点の選択肢に実際の選択が含まれる、(5) 決定点の時刻が単調非減少で決着AV以下。ARCHITECTURE §11 の本文は「4項目」と書いた直後に5項目を列挙している。コードは5項目（`plan_search.py` の `verify()`）。

### S-3.6 指標層

- 目的関数は3つだけ（`outcome`・`elapsed_av`・`enemy_hp_removed`）。残りは診断量で、方向も単調性も持たない。
- `analysis.rank_key`：勝利は `(0, 撃破AV)`、非勝利は `(1, -削ったHP)`。昇順で最小が最良。時間切れを経過AVで並べない。総ダメージでなく削ったHP（オーバーキルを数えない）。
- `BattleResult.enemy_hp_removed` / `enemy_hp_total` はエンジンが直接持つ（ログから復元できないため）。他の指標は `result.rows` から数える。
- 耐久は目的関数にも制約にも入れない（S-1.8）。部分的な死は罰されない。

### S-3.7 0行動値の閉包（`docs/BURST_CLOSURE.md` の要点）

- 必殺技も即行動も行動値を消費しない。局面から経過行動値を進めずに撃てる必殺技の並べ方を総当たりして、最良の葉を探す。
- **起点は「必殺技の解決が全て終わり、次に行動値が動く直前の状態」。** 決定点ごとではなく局面ごとに取る。
- **前置は台本ではなく「起点時点の決定点列」**（`SnapPlan.snap_script`）。`script` を前置にすると葉が再生できない。
- 局面の同値（合流）の指紋は、含めるものを人が列挙しない。同じ指紋と言った葉を検査で突き合わせる。
- 総当たりの前にキット既定の手順を1本なぞって葉に記録する。これで `B <= A` が構成的に保証される。
- `Plan._base_action` が `id(member)` キーなので `deepcopy` すると、例外なしに既定方針へ落ちる点に注意（否定された算法 N-11 の理由）。

---

## S-4. 探索研究の結論

### S-4.0 現在の基準

- **ビーム探索**：Score A の幅 24 と幅 96 を基準にする（K-11、K-25）。
- **予算固定の探索**：`budget_search.py --key fingerprint`（決定点の局面指紋で枝を散らす）。K-06 で 4.5M×3 の予算 63.2911 内の台本を発見した。
- **局面指紋ビーム**：`beam/fingerprint`（`fingerprint_beam.py`）。Score A とは別算法。
- 研究全体の主軸（K-40）：良い継続方針で準備の価値を評価し、完走できた良い台本を保持して改善する。
- 4.5M×3 の既知の最適解は 63.3AV（63.2911）、5.3M 単体の最適値は 41.381593AV（X-08）。
- 数値は出典の条件（同じ編成・装備・固定乱数・予算）の中でだけ比較する。条件をまたいだ勝率は作らない。

判定の語：**採用**（既定または基準として使っている）、**採用候補**（有望だが既定にしていない）、**部品**（局所部品として残す）、**不採用**（効果が出なかった）、**否定**（仮説が反証された）、**提案**（未実施）。

### S-4.1 結論表（K-01〜K-56）

出典のリンクは本文のアーカイブ先。各レポートの本文（実験条件、全結果表、費用、再実行手順）は出典を見る。K-04・K-08・K-09・K-13・K-41〜K-49 は欠番。

| ID | 出典 | 何を試したか | 判定 | 根拠の数値 |
|---|---|---|---|---|
| K-01 | [EXPERIMENTS_v34.md](../_archive/solver_docs/EXPERIMENTS_v34.md) 検証2・検証5 | バフ充足度ペナルティを順位に入れる／決定点の局面指紋で組を作る | ペナルティは否定、局面指紋は採用 | ペナルティでは順位が1つも動かず最小幅128で同一。指紋方式で 63.3 に幅88・1,567戦で到達 |
| K-02 | [HANDOFF_v23_landscape.md](../_archive/solver_docs/HANDOFF_v23_landscape.md) 1・3 | 窓DP、決定空間の縮約、必殺のみの探索空間、11手法比較 | 縮約・必殺のみは否定 | 同時刻縮約の一致率10%。必殺12手の全列挙の最小 115.5 で正解 74.0 に届かない。chokudai と restart だけ 74.0 到達 |
| K-03 | [HANDOFF_v25_closure.md](../_archive/solver_docs/HANDOFF_v25_closure.md) 9・v25 実験22 | 否定リスト #1〜#13、Score B（閉包スコア） | N-01〜N-13。Score B は必要幅で優位 | 4.5M×3 で A は幅256/8,253戦、B は幅96/6,552戦（必要幅 −62.5%、戦闘数 −20.6%） |
| K-05 | [HANDOFF_v33_buff_penalty.md](../_archive/solver_docs/HANDOFF_v33_buff_penalty.md) 7-1 | （落とし穴）ログの丸め | 規約として残す | `elapsed_av` は小数1桁。予算 63.2911 の決着は 63.3 と記録されるので `round(budget, 1)` で比べる |
| K-06 | [HANDOFF_v34_reached.md](../_archive/solver_docs/HANDOFF_v34_reached.md) 0・2 | `budget_search.py` の予算固定探索 | 採用 | 予算 63.2911 内の台本を幅88・1,567戦で発見。Score B（幅96・6,552戦）の約 1/4.2 |
| K-07 | [HANDOFF_v36_solver.md](../_archive/solver_docs/HANDOFF_v36_solver.md) 0・3 | 神託（既知最良の予算）を外した求解器、窓つき chokudai | 採用（`solve/bisect2`） | 4.5M×3 で 63.3、12M単体で 167.6 に神託なしで到達。素の chokudai は 4.5M×3 で未到達、窓4×16本で 63.3/1,394戦 |
| K-10 | [ANALYTIC_COMBAT.md](../_archive/2026-11-27_inventory/sabersim/docs/ANALYTIC_COMBAT.md) 1 | 条件付きの式、制約一括、HP 逆算、資源条件からの連携生成 | 式・HP 逆算は部品、資源フィルターは否定 | 172手番・3,376 AP 比較が一致。HP 逆算は単体51条件一致、複数敵に反例。資源フィルターは修正後 1勝6敗1同（完遂率 95.7% 対 59.6% でも撃破は改善せず） |
| K-11 | [BEAM_FINISHER_COMPARISON.md](../_archive/2026-11-27_inventory/sabersim/docs/BEAM_FINISHER_COMPARISON.md) 結果・判断 | 準備＋致死判定 対 既存ビーム | 不採用（部品として保持） | 600評価で幅24/96 が5条件すべてで準備試作より早く撃破（例 4.5M×3：213.2 対 126.7） |
| K-12 | [BUFF_FINISHER.md](../_archive/2026-11-27_inventory/sabersim/docs/BUFF_FINISHER.md) 冒頭 | 現在のバフ・弱体から致死を判定し必殺の保留を解く | 部品 | 改善例あり。バフを一律に溜める方針には敗北例 |
| K-14 | [CONSTRAINT_BUDGET.md](../_archive/2026-11-27_inventory/sabersim/docs/CONSTRAINT_BUDGET.md) 1 | 合成2人・500AV の制約求解に時間を与える、整数時間、同一状態 DP | 採用（参照解として） | HP35 は 250AV を 28.52秒、HP60 は 406.25AV を 247.91秒で最適性証明。DP は 0.0507秒。実4人へは外挿しない |
| K-15 | [CONTINUATION_BEAM.md](../_archive/2026-11-27_inventory/sabersim/docs/CONTINUATION_BEAM.md) 冒頭・2 | 学習継続をビームの途中評価に使う | 採用候補 | 学習継続は既定継続に 4勝1分1敗。初期台本だけ替えると 0勝6分0敗 |
| K-16 | [DAMAGE_BOUND_PRUNING.md](../_archive/2026-11-27_inventory/sabersim/docs/DAMAGE_BOUND_PRUNING.md)（exp76） | 単体HPと瞬間ダメージ上限による枝刈り | 不採用 | 追加の枝刈り0件、壁時計 256.5→262.9秒。式は 363.771579AV を返したが実際は 363.605503AV で撃破し、下限にならない |
| K-17 | [DEADLINE_REPAIR.md](../_archive/2026-11-27_inventory/sabersim/docs/DEADLINE_REPAIR.md)（exp71） | 締切に足りない HP で2手修正を順位付け | 不採用 | 9条件すべて同じ最速撃破AV・同じ最終台本。新たな撃破AVは出ない |
| K-18 | [DECISION_VALUE.md](../_archive/2026-11-27_inventory/sabersim/docs/DECISION_VALUE.md) | 少数情報の決定木で Saber 必殺の判断（初回） | K-19 に置換 | 教材が2択局面に偏った（学習側 {2:87, 3:10}） |
| K-19 | [DECISION_VALUE_RICH.md](../_archive/2026-11-27_inventory/sabersim/docs/DECISION_VALUE_RICH.md) 結論 | 同上（教材を広げた追試） | 1手決定器としては否定 | 局所的中 64.3%→69.3% でも実戦闘4条件すべて悪化。誤りの例：本人 END で強化が切れ必殺威力が約31%落ちる待ち |
| K-20 | [EVENT_REPAIR.md](../_archive/2026-11-27_inventory/sabersim/docs/EVENT_REPAIR.md) 冒頭 | 準備と攻撃使用の区間修正（exp52） | 不採用（標準化見送り） | 1手指定に対し seed521 で 2/3/1、seed997 で 1/4/1 |
| K-21 | [EXPERT_POLICY.md](../_archive/2026-11-27_inventory/sabersim/docs/EXPERT_POLICY.md) 冒頭 | ビーム教師の模倣学習、EP の将来予測、戦闘でのモデル選択（exp49） | 部品 | 戦闘で選ぶとビーム教師が固定3継続教師に 5勝1敗。上位2候補確認はビームに 3勝1分2敗（実行時 1,462 対 9,458戦、総費用は非同一）。3wave はビームだけ撃破 |
| K-22 | [FIXED_WIDTH_MERGE.md](../_archive/2026-11-27_inventory/sabersim/docs/FIXED_WIDTH_MERGE.md)（exp72） | 幅選抜前に同じ戦闘状態を統合 | 不採用 | 改善は1設定のみ（533.0→527.0AV）、壁時計は3設定とも 16〜20% 増 |
| K-23 | [FRONTIER.md](../_archive/2026-11-27_inventory/sabersim/docs/FRONTIER.md) 1・5 | 直接求解路線の棚卸し | 地図として要点を残す | 全戦闘の最適行動列を閉じた式で出した結果は無い。「解析的求解は不可能」は根拠なし |
| K-24 | [GRADIENT_VALIDATION.md](../_archive/2026-11-27_inventory/sabersim/docs/GRADIENT_VALIDATION.md) 結論 | 確率方針（PG）と台本修正（exp46） | 置換は否定、補助候補 | 幅24・上限3,072戦に対し PG は 2勝3敗1分、PG＋修正は 2勝4敗0分 |
| K-25 | [LARGE_BUDGET.md](../_archive/2026-11-27_inventory/sabersim/docs/LARGE_BUDGET.md) 判断 | 3,000戦上限で Score A/B・方針＋修正（exp41） | ビームを基準として維持 | 幅384 は最良にならない。Score B の実使用 5,847・3,586戦で上限超過。方針＋修正は seed で勝敗が入れ替わる |
| K-26 | [MECHANICS500.md](../_archive/2026-11-27_inventory/sabersim/docs/MECHANICS500.md) 1 | 力学（AP 消費・減算位相・EP 閾値）による保持の自動解除（exp32/33） | 部品（候補生成） | 1,192組で 671改善・261悪化・260同点、各条件の最良は 4勝4敗 |
| K-27 | [PREPARATION_FINISHER.md](../_archive/2026-11-27_inventory/sabersim/docs/PREPARATION_FINISHER.md) 1 | 短い準備変更と致死判定の組合せ（exp39） | 部品 | 既定比で 12M 402.7→343.8AV、14M 402.7→360.0AV。ビームとの比較では劣後（K-11） |
| K-28 | [REAL_PARTY_MODEL.md](../_archive/2026-11-27_inventory/sabersim/docs/REAL_PARTY_MODEL.md) 冒頭・4 | 実4人の独立数値状態モデル（exp43） | 部品（参照解） | 単体39条件で状態一致。2M は 41.3816AV をモデル内最適と確認。12M/14M は 268.9873AV（未証明）。10-21 訂正：5.3M は 43.556536→41.381593AV |
| K-29 | [REFINED_SCHEDULE.md](../_archive/2026-11-27_inventory/sabersim/docs/REFINED_SCHEDULE.md)（exp70） | 実行不能な台本から制約を追加する局所探索 | 採用候補 | Score A に 1,536戦時点で 5勝1敗。再生前に候補 39,833 件を除外、途中違法は 32/4,701 再生 |
| K-30 | [RESIDUAL_FINISH.md](../_archive/2026-11-27_inventory/sabersim/docs/RESIDUAL_FINISH.md)（exp56〜69） | 既定ロールアウトの実測撃破AVを使う残差学習ほか | 残差学習は否定。500AV 上限の撤廃は有効 | 完走＋残差は完走 Score A に 0勝3分3敗。Score A の撃破は 500AV 版 2/6 から完走版 6/6。exp57〜69 の個別結論は出典の節見出しを見る |
| K-31 | [RESIDUAL_HORIZON.md](../_archive/2026-11-27_inventory/sabersim/docs/RESIDUAL_HORIZON.md)（exp55） | 教師ロールアウトの延長と探索上限の延長 | 上限延長は採用候補、残差ビームは不採用 | 延長教師で誤差 85.33→44.18AV、221.02→45.11AV。残差ビームは Score A に劣後。上限 1,000AV で4条件中3条件を撃破 |
| K-32 | [SEARCH500.md](../_archive/2026-11-27_inventory/sabersim/docs/SEARCH500.md) 監査・結果 | ビーム幅、1判断変更、区間変更、ターン境界からの再開（exp30/31） | 再開評価器は採用候補。幅拡大と保留まとめは不採用 | 600評価で幅96 は幅24 を上回らない。再開は 24 後半すべて一致、1例で 1.85倍。`max_depth=0` の誤表示を修正（`stopped_by="depth"`） |
| K-33 | [SEARCH_ALTERNATIVES.md](../_archive/2026-11-27_inventory/sabersim/docs/SEARCH_ALTERNATIVES.md) 1 | 木を使わない方式（CEM 方針、完成台本修正、締切評価） | CEM＋台本修正は採用候補。HP 積分評価は否定 | 2wave で 334.3/314.5AV 対 beam 344.1AV。30M単体ではビームに両 seed で負け |
| K-34 | [SEMANTIC_VALUE.md](../_archive/2026-11-27_inventory/sabersim/docs/SEMANTIC_VALUE.md) 冒頭 | バフの威力差・EP 収支・自身の教材の追加（exp48） | 置換は否定 | バフ追加は基準に6勝、併用は 3勝3敗、自身の教材は 1勝5敗。既存ビームが全6条件で上 |
| K-35 | [SMOOTHING500.md](../_archive/2026-11-27_inventory/sabersim/docs/SMOOTHING500.md) 5・6 | 戦闘状態そのものの平滑化、確率方針の平滑化 | 状態平滑化は否定 | 合成2人で厳密最適 406.25AV に対し約 350AV と予測し、合法化後 437.5AV |
| K-36 | [SUFFIX_REGENERATION.md](../_archive/2026-11-27_inventory/sabersim/docs/SUFFIX_REGENERATION.md) 冒頭 | 強制処理中の撃破の見落とし修正、同じ変更後の後半再生成（exp54） | 修正は採用。同じ1手＋同じ継続の再計算は不採用 | 5.3M 43.56→41.38AV。学習再生成は旧台本対応に 0勝3分3敗、844候補中782 は比較済み |
| K-37 | [SYMBOLIC_REAL_BURST.md](../_archive/2026-11-27_inventory/sabersim/docs/SYMBOLIC_REAL_BURST.md) 1 | 実4人の固定反応窓を Z3 で解く（exp44） | 部品（局所参照解） | 残HP約400万で最小5必殺を 4.23秒。約600万・800万は UNSAT。戦闘全体の最適化ではない |
| K-38 | [WITNESS_RETENTION.md](../_archive/2026-11-27_inventory/sabersim/docs/WITNESS_RETENTION.md) 冒頭 | 上位2候補確認で後続台本を保持・再利用（exp51） | 再計算削減として採用候補 | 512戦上限で 0勝6分0敗、同じ全行動列を 1,498→1,131戦（約 −24.5%） |
| K-39 | [LEARNING_LITERATURE.md](../_archive/2026-11-27_inventory/sabersim/docs/LEARNING_LITERATURE.md) 1 | 判断学習の一次資料13本の調査 | 参照のみ | 性能検証ではない。後続の実測は K-34 |
| K-40 | [RESEARCH_SYNTHESIS.md](../_archive/2026-11-27_inventory/sabersim/docs/RESEARCH_SYNTHESIS.md) 1・2 | 全路線の統合判断 | S-4.0 に反映済み | 主軸は「良い継続方針で準備の価値を評価し、完走できた良い台本を保持して改善する」 |
| K-50 | [RESULTS_exp45.md](../_archive/2026-11-27_inventory/cloud_results_2026-10-21/sabersim_exp45/RESULTS_exp45.md) 結論 | 許容的な撃破時刻下界による A* | 否定（打ち切り） | 下界は反証検査で違反0だが 12M で刈り込み0件 |
| K-51 | [README.md (exp46)](../_archive/2026-11-27_inventory/cloud_results_2026-10-21/sabersim_exp46/README.md) 主な結果 | 行動列の連続化・FEM 的な解法 | 否定 | 最短撃破時刻は HP の階段関数（0.125M〜5.375M で 41.38AV 一定、7M までに6段） |
| K-52 | [REPORT_exp53.md](../_archive/2026-11-27_inventory/cloud_results_2026-10-21/sabersim_exp53/REPORT_exp53.md) 0、[ERRATA_2026-10-21.md](../_archive/2026-11-27_inventory/cloud_results_2026-10-21/sabersim_exp53/ERRATA_2026-10-21.md) | DDLS（締切双対・致死判定つき分枝限定） | 部品（研究） | 6.5M で素の A* 6,794展開・14.3秒 → DDLS 1,635展開・4.6秒。§0-5「探索回避は不可能」は撤回済み（X-09） |
| K-53 | [SOLVER_PROPOSAL_v44.md](../_archive/2026-11-27_inventory/cloud_results_2026-10-21/proposals/SOLVER_PROPOSAL_v44.md) | 状態明示型の最良優先＋許容的下界の求解器 | 提案（未実施） | — |
| K-54 | [GEAR_MARGIN_PLAN.md](../_archive/2026-11-27_inventory/cloud_results_2026-10-21/proposals/GEAR_MARGIN_PLAN.md) | 手順固定での装備の余裕解析 | 提案（未承認） | — |
| K-55 | [CLAUDE_HANDOFF_2026-10-21.md](../_archive/2026-11-27_inventory/sabersim/docs/CLAUDE_HANDOFF_2026-10-21.md) 取り込んだ発見 | exp53 の発見の再現 | 採用（K-36 の修正） | 6.5M で因果上限 C により 13,311→3,725 遷移、76.555948AV を再現 |
| K-56 | [CLAUDE_REPLY_2026-10-21.md](../_archive/2026-11-27_inventory/sabersim/docs/CLAUDE_REPLY_2026-10-21.md) 0・2・6 | 修正の監査と次の実験計画 | 修正は妥当。計画は未実施 | exp53 側の誤り2件（締切と暫定解の混同、定数の直書き）。次の実験はユーザー確認後 |

### S-4.2 否定された算法（N-01〜N-27）

再提案を防ぐための一覧。N-01〜N-13 は [HANDOFF_v25_closure.md](../_archive/solver_docs/HANDOFF_v25_closure.md) §9 の表（#1〜#13）の転記。

| ID | 路線 | 否定の理由・出典 |
|---|---|---|
| N-01 | 下界を「残HP ÷ ダメージ速度上限」で強化（v22 exp3） | 出力が階段関数。`S + D×T` 型は段差ぶんの切片が要り、S を段差より小さくすると最適解を切り、大きくすると下界が恒等的に0になる。4.5M では Φ(0)=12.93M が総HP 13.5M の95.8% |
| N-02 | 状態の合流／動的計画法（v22 exp4） | 重複7.8%、劣後ノード0。ただし指紋に敵HPと経過AVを入れていたので完全な否定ではない |
| N-03 | 初期暫定解の注入（v22 exp5） | 神託シードでも1.24倍 |
| N-04 | 幅の収束を根拠にした品質保証（v22 exp6） | 幅1〜30が全会一致で+12.4%外す |
| N-05 | limited discrepancy search（v22 exp7） | 4.5M で C(19,8)=75,582 > 厳密解 9,080戦闘 |
| N-06 | 敵HP無限の緩和を上限に使う（v22 exp10） | 撃破時のEP付与が消えて必殺技が減り、実戦闘の Φ を下回る |
| N-07 | 窓の動的計画法（v23 exp12） | 全距離帯で干渉が残る |
| N-08 | 決定空間の縮約（同時刻＝等価）（v23 exp13） | 一致率10%。順序が結果を変える |
| N-09 | 必殺技のみを探索空間とする（v23 exp14b） | 最適解が空間の外（必殺技のみの最小は115.5） |
| N-10 | ビーム幅を上げる（v23 exp14） | 幅100でも 83.2。効くのは幅ではなく破棄の可逆性 |
| N-11 | 評価器の warm start（v23） | 上限が約2倍。`Plan._base_action` が `id(member)` キーなので deepcopy すると例外なく既定方針に落ちる |
| N-12 | （取り消し）スコアBでビームを速くする（v25 実験22） | 一度は否定と書かれたが、A の幅が足りていなかっただけ。A は幅256/8,253戦、B は幅96/6,552戦。**否定ではなく取り消し済み** |
| N-13 | バフ充足度によるペナルティを順位付けに入れる（v34 実験27） | 順位が1つも動かない（K-01）。キット既定の尾が前置の違いを均す盲点を相続する。同じバフ充足度でも決定点の局面から読めば効く |
| N-14 | 資源フィルターによる必殺連携の選別（K-10） | 修正後 1勝6敗1同。フィルターの向きがモデルと逆（MODEL 第2部 (f)） |
| N-15 | 瞬間ダメージ上限による枝刈り（K-16） | 下限保証にならない |
| N-16 | 締切残HPによる2手修正の順位付け（K-17） | 新たな撃破AVが出ない |
| N-17 | 少数情報の決定木を1手決定器に使う（K-19） | 実戦闘4条件すべて悪化 |
| N-18 | 幅選抜前の同状態統合（K-22） | 壁時計が増え、改善は1設定のみ |
| N-19 | PG（確率方針）による全面置換（K-24） | 2勝3敗1分 |
| N-20 | Score B をそのまま大予算で使う（K-25） | 実使用で上限超過 |
| N-21 | 完走ロールアウトの残差学習（K-30） | 完走 Score A に 0勝3分3敗 |
| N-22 | 500AV 教師の残差ビーム（K-31） | Score A に劣後 |
| N-23 | HP 積分報酬を最終目的に使う（K-33） | 評価関数として否定 |
| N-24 | 情報・教材を増やせば改善する（K-34） | 自身の教材は 1勝5敗 |
| N-25 | 戦闘状態の直接平滑化（K-35） | 合法化後 437.5AV（厳密最適 406.25AV） |
| N-26 | 許容的下界による A*（K-50） | 12M で刈り込み0件 |
| N-27 | 行動列の連続化・FEM（K-51） | 最短撃破時刻が HP の階段関数 |

### S-4.3 研究記録の所在

実験スクリプト（`exp*.py` ほか、`../_archive/2026-11-27_inventory/sabersim/` 直下）、実験レポートと引き継ぎメモ、クラウド実験の結果（`../_archive/2026-11-27_inventory/cloud_results_2026-10-21/`）は、整理でアーカイブへ移した。再実行手順はレポート本文とスクリプトの docstring にある。過去の引き継ぎメモ（v22〜v36）は `../_archive/solver_docs/`。

---

## S-5. 必殺技の割り込み順序

出典：`docs/ULTIMATE_ORDER.md`、ARCHITECTURE §4「EP変化と必殺技の判定」。

### S-5.1 三層の分担

| 層 | 内容 |
|---|---|
| 硬いルール | 生存かつ EP 満タンの味方だけが候補に入る。破れない |
| ヒューリスティック | キットの `ultimate_trigger_policy` と `ultimate_priority`。既定値を決めるだけで、候補を絞らない |
| 選択 | 台本または探索。候補の誰でも指名できる |

キットの方針が「撃たない」と言った味方も、台本は名指しできる。

### S-5.2 優先度

`Character.ultimate_priority`（大きいほど先。同値は編成順）。値は各キットの `ULTIMATE_PRIORITY` 定数（コードで確認済み）。

| キャラ | 値 | 理由 |
|---|---|---|
| Tribbie | 4 | バフ役。先に撃って後続に結界と与ダメージアップを乗せる |
| Huohuo | 3 | 回復と攻撃力バフを先に配る |
| MortenaxBlade | 2 | 結界の展開を火力役より先に済ませる |
| Saber | 1 | 味方のバフを受けてから撃つ |
| 仮の味方 | 0 | 既定値 |

### S-5.3 流れ

必殺技を発動できる位相に到達した後の「誰が撃つか」だけをここで定める。いつ発動できるかは S-1.5。

1. 正規の必殺窓（深さ0）に到達する。
2. 生存かつ EP 満タンの味方を集める（候補）。空なら終了。
3. `party.ultimate_order_policy` に「誰が撃つか」を問う。既定：キット方針が撃つと言った中で優先度最大の1人（誰もいなければ `None`）。台本：決定点 `ultimate_order`。選択肢は候補全員の名前と `None`。
4. `None` なら終了。それ以外ならその1人を発動する。
5. 反応位相なら追加攻撃を先に確認して最初に戻る（その必殺技で満タンになった味方も同じ窓で撃てる）。

- 行動の途中（`_depth > 0`）では発動しない。
- 同じ反応窓の巡回は16回まで（追加攻撃も1回として数える）。超えたら `UltimateLoopError`。
- 呼び出し口は3か所に固定されている（`check_architecture.py` の「必殺技判定の呼び出し口」）。

### S-5.4 なぜ真偽値ではなく「誰が撃つか」か

v23 までの `ultimate_trigger_policy(character, ctx) -> bool` は、保留した側に戻ってこなかった。「他人が撃ち終わったので聞き直す」契機が無かったため、4.5M×3体・台本150本で「同時刻に複数が満タン かつ 保留した側がその時刻に再判定されない」が251件あった。順序を1つの選択にするとこの問題が構造的に消える。

| 方式 | 決定点の数 | 各決定点の選択肢 | 葉の数 |
|---|---|---|---|
| 真偽値（v23） | 最悪 k² | 2 | 2^(k²) |
| 順序（v24） | 最悪 k+1 | k+1 | (k+1)^(k+1) |

k=3 なら 512 対 256。既定台本の実測（4.5M×3体）は決定点44個（`action` 14 / `ultimate_order` 30）、うち候補が2人以上あるのは2個。

### S-5.5 台本での書き方

`ultimate_order` の決定点で指定するのはキャラ名の文字列か `None`。

```python
script = [..., "MortenaxBlade", "Tribbie", "Saber", ...]   # 刃 → トリビー → セイバー
script = [..., None, ...]                                  # 今は誰も撃たない
```

選択肢は優先度の降順。台本どうしの比較は `core.policies.script_sort_key` を通す（素の tuple 比較は `None` と `str` で落ちる）。v23 以前の台本は互換性が無い（決定点の種別が `"ultimate"` から `"ultimate_order"` に変わった）。

---

## S-6. データ形式

### S-6.1 `gear/data/relic_stats.json`

厳選値のデータ。`gear/substats.py` がローダ。キーは `_comment`・`stat_map`・`slots`・`substat_rolls`・`roll_quality`・`builds`。

- `stat_map`：HSR 内部のプロパティ名（`HPDelta`・`HPAddedRatio`・`AttackDelta`・`AttackAddedRatio`・`CriticalChanceBase`・`CriticalDamageBase`・`SpeedDelta` など12個）を `Stats` のフィールドへ対応づける。
- `slots`：部位（`head`・`hands`・`body`・`feet`・`sphere`・`rope`）別のメイン値。
- `substat_rolls`：サブのロール値。`roll_quality` は `high`・`mid`・`low`。
- `builds`：名前付きビルド（`ATK_CRIT`・`HP_CRIT`・`HP_SPEED`・`ATK_CRIT_FULL`・`HP_CRIT_FULL`）。`gear` から同名で公開される。
- 厳選値のパターンを増やすのは `builds` の追記だけで済む（コードは触らない）。

### S-6.2 `gear/data/enka_ids.json`

Enka / ゲーム内部の ID と、このシミュレータの実装の対応表。`enka_party.py` だけが読む。**表に無い ID は推測で埋めず「未実装」として扱い、報告に載せる。**

- `characters`：`avatarId` → キットのファクトリ名（現在4件）。
- `relic_sets`：セット ID → 実装名と必要部位数（現在7件）。
- `light_cones`：光円錐 ID → 実装名（現在4件）。
- `elements`・`paths`：StarRailRes の属性名・運命名 → シミュレータ側の表記。

### S-6.3 Enka 取り込み JSON（`gear/data/enka/`）

`enka_import.py` が取得時刻つきで毎回新しく書く（2ファイル）。

| ファイル | 内容 |
|---|---|
| `<UID>_<YYYYmmddTHHMMSSZ>.json` | 変換後のデータ。`schema_version` は 2。`enka_party.py` はこの版だけを読む |
| `<UID>_<YYYYmmddTHHMMSSZ>.source.json` | 変換に使った入力。`enka`（Enka の生レスポンス）、`starrailres`（名前・基礎値の参照データの抜粋）、`count`、`fetched_at`。`reconvert()` はこれだけから変換をやり直す（ネットワーク不要） |

変換後 JSON の主なキー：`schema_version`、`source`（`provider`・`endpoint`・`fetched_at`・`uid`・`region`・`ttl_seconds`・`scope`）、`name_resolution`、`property_naming`、`player`、`character_count`、`relic_count`、`characters`。各キャラは `avatar_id`・`character_name`・`tag`・`element`・`path`・`max_energy`・`position`・`assist`・`level`・`promotion`・`eidolon`・`base_stats`・`light_cone`・`relic_sets`・`substats_total`（6部位のメイン＋サブの合計。`substats` レイヤーの値）・`relics`・`skill_tree` を持つ。

- 数値は全て外部データから取る（遺物は Enka の計算済み `_flat.props`、キャラ名・属性・運命・最大EP・基礎値は Mar-7th/StarRailRes）。推測や手置きの値は入れない。
- 遺物のプロパティ名は `relic_stats.json` の `stat_map` のキーに揃える。Enka はサブステータスだけ末尾の `Base` を落とすので、無ければ `Base` を付けて探し、それでも無ければ止める。
- 小数は6桁に丸める。
- 旧形式（v1）は `gear/data/enka_<UID>.json` だった。整理でアーカイブへ移した。
- Enka API のエラーコード（400・404・424・429・500・503）の表は `enka_import.ENKA_ERRORS`。
- UID を含むファイルの扱い（git 管理、設定値化）は `.kiro/specs/repo-inventory-cleanup/security_report.md` を参照。この整理では変更していない。

### S-6.4 編成の組み立て（`enka_party.py`）

- キャラ：表にあれば当該キットのファクトリを呼ぶ（凸は Enka の値。基礎値・軌跡・スキルレベルはキットの定義）。表に無ければ「キット無しのキャラ」（既定方針で動き、**ダメージ0**）を実データの基礎値・属性・運命・最大EPで組む。軌跡の常時ボーナスは入らない。
- 光円錐：基礎値は常に Enka の値。効果は表にあれば実装、無ければ「効果未実装」の基礎値だけの光円錐。
- 遺物セット：トンネル（頭・手・胴・脚）とオーナメント（球・縄）を別々に数え、表の必要部位数を満たしたセットだけ適用する。
- 厳選値：6部位のメイン＋サブの合計。
- `format_report()` が足りないものを「不足」として列挙する。

### S-6.5 ログ CSV

- 列は `core/simulation.LOG_FIELDS`（37列）：`elapsed_av`・`turn_id`・`turn_kind`・`turn_owner`・`turn_phase`・`depth`・`actor`・`action`・`target`・`buffs_received`・`damage`・`extra_damage`・`sp_after`・`energy_after`・`ally_buffs`・`enemy_buffs`・`ally_hp`・`enemy_state`・`dmg_coeffs`・`toughness_dealt`・`broke`・`debuff_rolls`・`healing`・`sp_delta`・`actor_hp_cur`〜`actor_stats_extra`（詳細列）。
- `hsr_sim.py` は `log/battle_log.csv`、`plan_search.py` は `log/best_plan.csv` に書く。
- `elapsed_av` は小数1桁に丸めて記録される。比較は丸めを揃える（K-05）。
- 回帰の指紋はログ行から8列だけを選んで作る：`elapsed_av`・`actor`・`action`・`target`・`damage`・`extra_damage`・`sp_after`・`energy_after`。観測用の列を足しても指紋は変わらない。
- `baseline.pkl` は `regression.py save` が作る作業ファイルで、commit しない（`.gitignore` 対象）。

---

## S-7. 既知の未実装事項

出典：ARCHITECTURE §9、`enka_party.py`、MODEL 第3部、`docs/content/*/*.md` の「実装差分」節。

| 項目 | 状態 |
|---|---|
| 弱点撃破ダメージ | `reduce_toughness` は撃破状態にするだけで、ダメージを発生させない |
| 敵のダメージ計算 | `Enemy.flat_damage` の固定値。式が未実装。被ダメージ軽減と敵の攻撃力の増減（`flat_damage × (1 + 敵の atk_pct)`）だけが適用され、**防御力が一切効かない**。耐久で効くのは最大HP・被ダメージ軽減・治癒量・ヘイトの4つ |
| 敵の火力の窓 | 固定値ゆえに「無傷」と「全滅」の間が狭い（S-1.8） |
| キャラの配置 | 未実装。「隣接」は先頭からの並び順で代用 |
| キャラのキット | 4体だけ（Saber・Tribbie・Huohuo・MortenaxBlade） |
| Enka 表に無いキャラ・光円錐・遺物セット | キャラは代役（ダメージ0、軌跡の常時ボーナスなし）、光円錐は基礎値のみ、セット効果は未適用（S-6.4） |
| デバフ耐性（種別ごとの抵抗） | 未実装。`(1 - 効果抵抗)` までしかなく、束縛・凍結などの種別別抵抗が入らない |
| デバフの解除 | 未実装。`Buff` にバフとデバフの区別が無く「デバフだけ消す」が書けない（MortenaxBlade 昇格2後半が保留の理由） |
| 秘技 | 4体とも実装済み（Huohuo は 2026-11-28 に追加、X-01）。GUI ではキャラごとに使う・使わないを切り替えられる |
| `CAPTAIN_4PC` の4セット効果 | 未実装（2セットの常時分のみ） |
| `mortenax_blade_enhanced_basic` | どの回帰ケースでも発火しない（`hp <= 1` の窓が狭い） |
| `on_before_knocked_out` / `on_knocked_out` | 回帰ケース「倒れた味方」で戦闘不能の経路は通るが、フックを持つキットが無く実装の中身は未検証 |
| 台本探索の結果の保存 | `plan_search.py` は最良の台本を標準出力と `log/best_plan.csv` に出すだけ。台帳・N構成の横断比較は未実装 |
| `log_analyzer.py` | 整理でアーカイブへ移した（`../_archive/2026-11-27_inventory/sabersim/log_analyzer.py`）。CSV だけを読む4タブの GUI で、`core/` も `analysis/` も import しない独立ツールだった |
| GUI（Final_App） | 未着手（S-8） |

個別コンテンツの実装との差は、各 `docs/content/` ファイルの「実装差分」「実装との差異」「未実装・既知の限界」節にある（S-9）。

---

## S-8. Final_App への接続点

Final_App は FastAPI + React 等のローカル Web アプリで、**エンジンと GUI を分ける**。MVP は4人の AV タイムライン、通常攻撃／スキル／必殺技のループ、ビームサーチ。以下は既存モジュールの呼び口の整理で、GUI 側のコードは存在しない。

層構成上、GUI・API は「実行スクリプト」側に置き、`core/` に GUI 依存を入れない（S-2.1、不変条件 1・10）。

### S-8.1 エンジンの呼び口

`core/engine.py`（外から import するのはここだけ）の `run_simulation(party, enemies, max_time, csv_path=None, ..., settings=None, initial_energy_ratio=0.5) -> BattleResult`。`SimSettings`（会心モード、`core/rng.py`）、`Party`、`Enemy`、`BattleResult` も同窓口から使う。編成・敵・装備は `hsr_sim.build_party()` / `build_enemies()` が既定の例。

### S-8.2 UID から編成へ

`enka_import.import_uid(uid, count=4, out_dir)` → JSON 2ファイル、`enka_import.reconvert(source_path)`、`enka_party.build_party(path)`、`enka_party.format_report(path)`。Enka API のエラー表（`ENKA_ERRORS`）と `schema_version` 2 の検査をそのまま使える。**UID は設定値として受け取る**（コードに直書きしない。設定値化案は security_report.md）。取り込み済み JSON に無いキャラは代役になる（S-6.4）ので、GUI は `format_report` の「不足」を表示すると親切。

### S-8.3 AV タイムライン

`BattleResult.rows`（ログ行、S-6.5）が源。`elapsed_av` が時刻、`actor`・`action`・`target`・`damage`・`sp_after`・`energy_after` が1行の内容。`depth` と `turn_*` 列でターン構造を復元できる。`snapshot_state()` が `ally_hp`・`enemy_state` を埋める。`elapsed_av` は小数1桁の丸めなので、比較時は丸めを揃える。

### S-8.4 行動ループ

`core/policies.py`（既定方針、`ScriptedPlan`、`Plan`）と `characters/plan_options.py`（合法手）。GUI からキャラの行動を指定するときは台本（S-3.5）として渡す。必殺技の発動順は S-5。反応窓の呼び出し口は3か所に固定。

### S-8.5 ビームサーチ

`plan_search.py`（Score A、`--width`、`install_party`・`install_scenario`・`install_score`）、`bench.py` の `run(scenario, budget, params)` 規約、`fingerprint_beam.py`、`budget_search.py`。注意：`install_*` はモジュール変数を差し替える。Web サーバで同時に複数の探索を受けるときはプロセスを分ける。`ProcessPoolExecutor` の子プロセスには差し替えが伝わらないので `initializer` で渡す設計になっている（S-3.5）。結果の保存は最良1本だけで、上位ルートの比較表示は未実装（S-7）。

### S-8.6 指標と順位

`analysis/metrics.py`（`BattleMetrics`、`compute_metrics`、`rank_key`）。目的関数と診断量を混ぜない（S-3.6）。

### S-8.7 既存の GUI 資産

`log_analyzer.py` は tkinter + matplotlib の診断 GUI で、整理でアーカイブへ移した。Final_App の GUI はこれを流用せず、表示項目の参考に留める。

### S-8.8 MVP に影響する未実装

撃破ダメージなし、敵は固定ダメージ、配置なし、キットは4体のみ、Enka 表に無いキャラはダメージ0（S-7）。

### S-8.9 機能と既存モジュールの対応表

[cleanup_plan.md §13](../.kiro/specs/repo-inventory-cleanup/cleanup_plan.md)（整理計画の「Final_App の機能と再利用する既存モジュール」）を正とし、ここには二重に持たない。

---

## S-9. コンテンツ個別仕様（`docs/content/`）

索引：[docs/content/README.md](docs/content/README.md)。追加するときは [SPEC_TEMPLATE.md](docs/content/SPEC_TEMPLATE.md) を使い、**「状態仕様」節と「実装差分」節（「実装との差異」「未実装・既知の限界」でも可）を必ず持つ**。`check_architecture.py` の `check_content_specs` が、索引の登録、`SPEC_TEMPLATE.md` の存在、各ファイルの両見出し、`characters/*_kit.py` と公開装備名の索引登録を検査する。

| 種類 | ファイル | 実装ID |
|---|---|---|
| キャラクター | [saber.md](docs/content/characters/saber.md)、[tribbie.md](docs/content/characters/tribbie.md)、[huohuo.md](docs/content/characters/huohuo.md)、[mortenax_blade.md](docs/content/characters/mortenax_blade.md) | `saber`・`tribbie`・`huohuo`・`mortenax_blade` |
| 光円錐 | [unrewarded_coronation.md](docs/content/light_cones/unrewarded_coronation.md)、[dance_dance_dance.md](docs/content/light_cones/dance_dance_dance.md)、[quid_pro_quo.md](docs/content/light_cones/quid_pro_quo.md)、[resolution.md](docs/content/light_cones/resolution.md) | `UNREWARDED_CORONATION`・`dance_dance_dance`・`quid_pro_quo`・`resolution_shines_as_pearls_of_sweat` |
| トンネル遺物 | [hawk.md](docs/content/relics/hawk.md)、[scholar.md](docs/content/relics/scholar.md)、[captain.md](docs/content/relics/captain.md) | `HAWK_4PC`・`SCHOLAR_4PC`・`CAPTAIN_4PC` |
| 次元界オーナメント | [salsotto.md](docs/content/ornaments/salsotto.md)、[vonwacq_art.md](docs/content/ornaments/vonwacq_art.md)、[glamoth.md](docs/content/ornaments/glamoth.md)、[sprightly_vonwacq.md](docs/content/ornaments/sprightly_vonwacq.md) | `SALSOTTO`・`VONWACQ_ART`・`GLAMOTH`・`SPRIGHTLY_VONWACQ` |

船長セットの表示名は `docs/content/relics/captain.md` と `gear/relic_sets.py` で食い違う（X-05）。実装IDは `CAPTAIN_4PC`。名前の照合は未了。

---

## S-10. 文書の来歴・矛盾・確認できなかった点

### S-10.1 来歴

- **変更履歴（v22→v43）**：`docs/ARCHITECTURE.md` は現行仕様 §1〜§13 だけにした。旧 §13-B〜§32 の変更履歴を含む v43 の全文は `../_archive/2026-11-27_inventory/sabersim/docs/ARCHITECTURE.md` にある。git の履歴（作業ブランチ作成前のコミット `4fb8339e4fece9f0d8a7e59758bae41478fc430d` 以前）にも残る。
- **過去版のスナップショット**：`../_archive/architecture_docs/ARCHITECTURE_v13.md`〜`ARCHITECTURE_v40.md`、v41 は `../_archive/2026-11-27_inventory/sabersim/docs/ARCHITECTURE_v41.md`（旧ターン処理の参照専用）。
- **引き継ぎメモ**：`../_archive/solver_docs/`（EXPERIMENTS_v25〜v34、HANDOFF_v22〜v36）。
- **実験レポート**：`../_archive/2026-11-27_inventory/sabersim/docs/`（S-4.1 の出典）。
- **過去メモの § 番号は当時の版の番号。** 例：HANDOFF_v34・v36 の「ARCHITECTURE.md §14」は、v43 の現行番号ではない（現行 §14 は旧版の変更履歴で、整理後は本体に無い）。直さない（X-11）。
- ARCHITECTURE は v43 で止まっている。その後の追加（Enka 取り込み、exp48〜exp76、`expert_policy.py`・`residual_beam.py` など）は ARCHITECTURE の §2 の表に載っていない（X-07）。現行の版は v43。v44 以降は提案上の番号で、`ARCHITECTURE_v44.md` は存在しない（X-12）。

### S-10.2 文書間・文書とコードの矛盾と、正しい内容

コード側の docstring・コメントは直していない。正しい内容をここに書く。

| ID | 事項 | 正しい内容 |
|---|---|---|
| X-01 | フォフォの秘技 | **解決（2026-11-28）**。`huohuo_on_technique` が敵それぞれに攻撃力-25%（基礎確率100%、2ターン）を `try_inflict_debuff` で付ける。敵の攻撃は固定値なので、`flat_damage` に `(1 + 敵の攻撃力%)` を掛ける形で効く |
| X-02 | `log_analyzer.py` の場所 | 実体は `sabersim/` 直下（現在はアーカイブ）。docstring の `tools/log_analyzer.py` は誤り |
| X-03 | 現行仕様から変更履歴への節参照 | ARCHITECTURE §2 の `bench.py`「§14-0」・`budget_search.py`「§14-2」は、整理前の v43 では節番号の付け替え漏れで変更履歴の別の節を指していた。見出しの照合による対応は、`bench.py` が旧 §20「14-0. 算法を統一的に評価する器を作った」（v34→v35）、`budget_search.py` の `--key` が旧 §21「14-2. EP階級は粗すぎた。組だけが決定点を読んでいる」（v33→v34）。いずれも退避先の v43 全文にある。`bench.py` の仕様は S-3 と `docs/ALGORITHM_INTERFACE.md` を見る |
| X-04 | 回帰「耐久」ケースの最低HP | 約13.75%（実測、S-1.8）。ARCHITECTURE §10 の表の「36.9%」は古い値。`regression.py` のコメントの「約14%」と一致する |
| X-05 | 船長セットの名前 | S-9 参照。4セット効果は未実装で一致 |
| X-06 | Enka 取り込みの記載 | 既存の設計文書に無い。S-6・S-7・S-8.2 がコード（`enka_import.py`・`enka_party.py`）を取り込み元にして書いた |
| X-07 | ARCHITECTURE の収録範囲 | v43 以降の追加が §2 の表に無い（S-10.1） |
| X-08 | 5.3M の最適値 | 41.381593AV（訂正後）。旧値 43.556536 は訂正前。関連文書は揃っている |
| X-09 | 「探索を回避できない」 | 撤回済み。正しくは「今回の方法では回避できなかった」（K-52）。「解析的求解は不可能」は根拠なし（K-23） |
| X-10 | 存在しないパスへのリンク | アーカイブした文書内のリンクは直していない（本文は保存のみ）。実体は S-4.1 の出典パスにある |
| X-11 | アーカイブ済みメモの § 参照 | 当時の版の番号（S-10.1） |
| X-12 | 版番号 | 現行は v43（S-10.1） |
| X-13 | `ARCHITECTURE_v41.md` | アーカイブ済み。ARCHITECTURE の前文と §2 の言及は新パスへ向け直した |
| X-14 | コマンドの書き方 | 本書と README は `python`（Windows）に統一。文書・docstring の `python3` は読み替える |
| X-15（追加） | `hsr_sim.py` の敵の HP | コードは HP 100,000,000 × 3体。ARCHITECTURE §10・§11 の「HP 200万 × 3体」はコードと一致しない（古い記述）。§11 の 140.6 / 126.6 / 41.4 AV は当時の 200万 での値で、現行の `hsr_sim.py` の既定では再現しない（再現は未確認） |
| X-16（追加） | `budget_search.py` の docstring | `--sweep` を例示するが、`argparse` に `--sweep` は無い（コード確認済み）。README は存在するオプションだけを載せる |

### S-10.3 確認できなかった点

- X-03 の対応づけは見出しの照合による推定（コードの参照先ではなく文書の見出し照合）。
- X-05：船長セットの正式名称は未確認。
- K 表の数値：出典の本文と機械的に突き合わせた。突き合わせ結果は整理の記録（`tools/_out/task13_kcheck.txt`）にある。
- `exp` 系スクリプトの現在の動作は、アーカイブ後に再実行していない。
