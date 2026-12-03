# ARCHITECTURE — 構造と拡張の規約

崩壊スターレイル戦闘シミュレータの設計資料。
**新しくこのコードを触る人（および AI）が、既存の設計を壊さずに拡張するために読む。**

この文書は実装から機械的に確認した内容で書いてある。
実装を変えたらこの文書も合わせて更新すること。

**版: v43**（変更履歴は §13-B 以降。新しい順）

### 文書の分担

| 文書 | 扱う内容 |
|---|---|
| `docs/ARCHITECTURE.md` | 骨格の規約。層・命名・不変条件・拡張手順。**キャラ固有の内容は書かない** |
| `docs/content/README.md` | コンテンツ仕様の索引と配置規約。キャラクター・光円錐・遺物・オーナメントを個別ファイルへ分ける |
| `docs/content/{characters,light_cones,relics,ornaments}/*.md` | 個別コンテンツの正本。原作仕様、状態の保持者・減算時点、実装との差異 |
| `docs/ULTIMATE_ORDER.md` | 必殺技の発動順の決め方（優先度と台本の関係） |
| `docs/LEARNING_LITERATURE.md` | 判断学習に使う一次資料、現行実験との照合、バフ・EP学習の検証方針 |
| `docs/SEMANTIC_VALUE.md` | バフ・EP特徴、木8本、同量の探索／自身の教材追加を新6条件で比較した実測 |
| `docs/EXPERT_POLICY.md` | 同じ教材でのビーム教師／固定3継続教師、次回必殺予測、戦闘によるモデル選択と上位2候補確認の実測 |
| `docs/RESEARCH_SYNTHESIS.md` | 解析・力学・台本改善・学習を横断した統合判断。継続方針、完成台本の保持、再開評価器を接続する検証の優先順位 |
| `docs/CONTINUATION_BEAM.md` | 学習継続をビームの途中評価へ組み込む比較。初期台本だけの対照、両継続の費用、同一前置での診断を記録 |
| `docs/WITNESS_RETENTION.md` | 上位2候補確認における次の手の保持・完全台本の再利用・問い合わせ済み最良の返却を切り分け、同予算ビームと比較する実測 |
| `docs/EVENT_REPAIR.md` | 準備と攻撃使用の区間修正を、1手指定・無関係な2手指定と同じ追加費用で比較。バフ期限の感度、同予算ビーム、部分を外す診断、候補表現の限界を記録 |
| `docs/SUFFIX_REGENERATION.md` | 同じ変更候補の後半だけを旧台本対応・既定方策・学習方策へ替える比較。Claude成果の強制撃破の不具合再現と修正も記録 |
| `docs/ARCHITECTURE_v41.md` | v41の固定スナップショット。旧ターン処理の参照専用 |
| `../_archive/architecture_docs/ARCHITECTURE_v*.md` | 過去版の固定スナップショット。参照専用 |

キャラの挙動が骨格側の設計を縛っている箇所（EP通知の契約など）は、
理由だけをこちらに書き、数値と条件はキャラの文書に置く。

---

## 1. 全体像

4層構造で、**依存は必ず上から下へ一方向**に流れる。逆流させないこと。

```
  実行スクリプト     hsr_sim.py / tests/test_saber.py / regression.py / plan_search.py
        │           編成・敵・装備を決めて run_simulation を呼ぶだけ
        ▼
  分析層             analysis/
        │           1戦闘の結果を比較のためのスカラーに畳む（§12）
        │           core/ しか import しない。描画の依存を持たない
        ▼
  コンテンツ層       characters/   gear/
        │           キャラのキット、遺物セット、光円錐、厳選値
        ▼
  エンジン層         core/
                    ターン進行・ダメージ計算・バフ・EP・ログ
```

**絶対の原則: `core/` は `characters/` `gear/` `analysis/` を import しない。**
エンジンは「誰が」ではなく「何が起きるか」だけを知っている。
特定のキャラ名や遺物名が `core/` に現れたら設計が壊れている。

**分析層は `core/` しか見ない。** 指標がキャラや装備の中身を知り始めると、
編成を変えるたびに指標層を直すことになり、「1構成=1行」の台帳が
編成ごとに違う形になる。`check_architecture.py` の
「依存の向き（analysis → core のみ）」が検査する。

`characters/` と `gear/` は互いに依存してよい方向が決まっている。
`characters/*_kit.py` は `gear.light_cones` を import する（既定の光円錐を持つため）が、
`gear/` は `characters/` を import しない。

---

## 2. ファイルごとの責務

### エンジン層 `core/`

| ファイル | 責務 | 行数目安 |
|---|---|---|
| `entities.py` | データ構造の定義。`Buff` `Character` `Enemy` `Party` `Countdown` `AttackResult`、フック収集（`collect_hooks` / `fire_hooks`）、バフの時間経過（`tick_buffs`）、ログ用のバフ表示（`format_buffs` / `format_all_buffs`）と詳細列の名前（`LOG_DETAIL_FIELDS`） | 中 |
| `stats.py` | `Stats` / `EnemyStats` / `StatSources`。レイヤー合計とバフ合成（`sum_buffs` / `effective_stats`）、ヘイト値（`current_aggro`）、被ダメージ軽減の乗算合成（`damage_taken_multiplier`）。**実行時間の大半がここなので、速度の前提が §13 にある** | 中 |
| `damage.py` | ダメージ計算式。会心・与ダメ・防御・耐性・被ダメ・撃破の各係数と、その内訳のログへの報告 | 小 |
| `energy.py` | EP の獲得と付与。回復効率、超過分の退避。被弾EP（`hit_taken`）も回復効率の対象 | 小 |
| `rng.py` | 乱数ストリームと会心モード（期待値 / 乱数）。`SimSettings` | 小 |
| `policies.py` | 既定の行動方針と必殺技発動方針。決め打ちシーケンス（`ScriptedPlan`）と、台本探索用の決定点インデックス方式（`Plan`） | 中 |
| `context.py` | **キットがエンジンを触る唯一の窓口** `BattleContext`。ダメージ付与・バフ操作・デバフ付着判定・追加攻撃・削靭・挑発・カウントダウン | 大 |
| `simulation.py` | ターンループ本体。行動値の進行、ウェーブ管理、戦闘開始時の初期EP充填（`initial_energy_ratio`）、ログの列定義（`LOG_FIELDS`）、`BattleResult`（決着の種類・経過AV・削ったHP） | 中 |
| `engine.py` | 上記をまとめて再公開する窓口。**外から import するのはここだけ** | 小 |

### コンテンツ層

| ファイル | 責務 |
|---|---|
| `characters/common.py` | `build_character()`。全キャラ共通の組み立て手順 |
| `characters/*_kit.py` | キャラ1体ぶんの実装。倍率定数・行動・フック・行動方針・ファクトリ |
| `characters/__init__.py` | ファクトリの再公開。`placeholder_ally` |
| `characters/saber_variants.py` | 比較用の行動方針バリエーション |
| `characters/plan_options.py` | 台本探索の**合法手の表**。「その決定点で何が選べたか」をキャラごとに返す（§台本探索） |
| `gear/relic_sets.py` | 遺物セット・オーナメント（状態を持たないもの） |
| `gear/effects/*.py` | 状態を持つセット効果（学者4セットなど） |
| `gear/light_cones.py` | 光円錐 |
| `gear/substats.py` | 厳選値の**ローダ**。JSON を読んで `Stats` に組み立てる |
| `gear/data/relic_stats.json` | 厳選値の**データ**。部位別メイン、サブのロール値、名前付きビルド |
| `gear/__init__.py` | 装備カタログの窓口。**外から import するのはここだけ** |

### 分析層 `analysis/`

| ファイル | 責務 |
|---|---|
| `analysis/metrics.py` | 指標。`BattleResult` を `BattleMetrics`（スカラーの束）に畳む。順位付け `rank_key`（§12） |
| `analysis/closure.py` | **0行動値の閉包**（burst closure）。行動値を進めずに撃てる必殺技の並べ方を総当たりする。起点の採取（`SnapPlan`）・置換表・`BurstCache` もここ。仕様は `docs/BURST_CLOSURE.md` |
| `analysis/__init__.py` | 指標の窓口。**外から import するのはここだけ** |

### 実行スクリプト

| ファイル | 責務 |
|---|---|
| `hsr_sim.py` | 通常の実行。CSV を `log/battle_log.csv` に吐き、指標を表示する。敵の数値の意図は §10 |
| `tests/test_saber.py` | セイバー単体の行動確認 |
| `regression.py` | **回帰テスト。挙動を変えたら必ず通す**（§8）。ケースごとの敵の水準は §10 |
| `plan_search.py` | **台本探索**。撃破AVを最小化する行動列を、下界による枝刈りつきで探す（§11）。`--score` で節点の値を選ぶ（`av` / `burst`） |
| `fingerprint_beam.py` | **局面指紋ビーム** `beam/fingerprint`。Score Aとは別算法。幅境界で `(score, bound)` が同じ枝だけを決定点の局面指紋ごとに巡回する |
| `macro_search.py` / `hybrid_search.py` | **AV500の実験用探索**。完成台本の変更・合法な後半修復と、少量のビーム探索で初期解を作る組み合わせ。通常の探索の既定値にはしていない。比較は `docs/SEARCH500.md` |
| `certify_search.py` | **小規模の検証用完全探索**。未解決の全前置を保持し、表示精度0.1 AVの上下界と証明状態を返す。AV500全体の高速求解を保証しない |
| `exp30_search500.py` / `exp30_engine_audit.py` / `exp31_checkpoint_probe.py` | AV500の算法比較、再計算費用・保証表示の監査、閉じたターン境界からの再開を通常再生と照合する実験 |
| `exp32_ap_mechanics.py` / `exp32_resource_mechanics.py` / `exp32_buff_mechanics.py` | AP飽和・wave・被弾資源・固有資源の閾値・バフ発動窓を実エンジンで検証する実験。観測とモデルの挙動変更を分ける |
| `exp33_mechanics_search.py` | 固定した既定方針の軌跡から、時刻ベース保留と力学を使う候補修復を同じ評価回数で比較する実験。既定探索には未採用 |
| `policy_search.py` / `trajectory_search.py` / `policy_trajectory_search.py` | 木を使わない実験用探索。状態から選ぶ13重みの方針をCEMで調整、完成台本の破壊・合法修復、および固定半分配分による組み合わせ。通常の探索の既定値にはしていない |
| `exp34_search_alternatives.py` / `exp34_export_best.py` | 木探索・方針探索・台本修正と締切/HP積分評価を共通予算で比較し、全台本を再生検証。事後最良の通常CSV・判断一覧も出力。結果は `docs/SEARCH_ALTERNATIVES.md` |
| `exp35_analytic_trace.py` / `exp35_constraint_model.py` | イベント条件付きAP再構成と、合成2人模型の制約最適化・独立全探索・エンジン照合。制約実験の任意依存は `requirements-analytic.txt` |
| `constraint_clock_model.py` / `constraint_state_dp.py` / `exp42_*.py` | 同じ合成2人・500 AV模型で求解予算を増やし、厳密な整数時間の期限判定、同一状態を統合するDPと照合。実編成全体のモデルではない。結果は `docs/CONSTRAINT_BUDGET.md` |
| `real_party_model.py` / `model_rng.py` / `real_party_solver.py` | 現在の実4人・装備・単体敵の独立した数値状態モデル、完全状態と乱数の共有、モデル上の最速到達探索とビーム。汎用コンパイラや全戦闘の記号的制約式ではない |
| `real_party_validation.py` / `exp43_*.py` | 数値モデルを通常エンジンの各判断点・手番境界・乱数と照合し、開始から撃破までの台本を求解・通常再生・CSV出力する。結果は `docs/REAL_PARTY_MODEL.md` |
| `symbolic_burst_model.py` / `symbolic_burst_validation.py` / `exp44_*.py` | 実4人の固定反応窓をZ3の制約式にし、未知の必殺順序、EP・バフ・追撃・hit単位HPを接続して求解。数値行動列の事前列挙は行わない。有界・有理数模型であり、全戦闘の時刻最適化ではない |
| `smooth_combat_policy.py` / `smooth_combat_relaxation.py` / `exp45_*.py` | AV500の平滑化実験。実4人では厳密な数値モデル／通常エンジン上の確率方針と目的関数を平滑化し、勾配・ES・対照群・既存ビームを比較する。状態そのものの混合は合成2人模型だけで検証し、予測値と通常再生の結果を区別する |
| `gradient_search.py` / `exp46_*.py` | 共通評価入口に対応した確率方針と台本修正の併用。全方式を通常エンジンで評価し、3seedとビーム3幅の総費用、指紋ビーム、従来CEM＋修正を比較する。数値モデルや既知の勝ち台本を種にしない |
| `decision_value.py` / `exp47_*.py` | Saber必殺の同一局面からの選択を3種類の後半方針で通常評価し、小さい決定木で候補を順位付けする実験。局面単位の的中と実戦闘の成績・確認費用を分け、教材拡充、固定モデルの診断、END前後の威力差を記録する |
| `continuation_beam.py` / `exp50_*.py` | 実験用の学習継続ビーム。既定／学習／両方の継続を通常エンジンで評価し、方針ごとの正確な結果再利用と予算を管理。初期台本対照、固定モデル、新6条件、同一前置の事後診断を比較する。既存探索の既定値には未採用 |
| `witness_rollout.py` / `exp51_*.py` | 実験用の上位2候補確認。前回台本の次の手の保持と、その元の継続の正確な再利用を分離し、予算切れには整合する残り台本を実行する。全問い合わせは通常エンジンの前置・全状態・乱数を照合。オフラインの最良完成台本も別に保存し、返却行動列を独立再生する |
| `event_repair.py` / `exp52_*.py` | 実験用の完成台本の区間修正。イベントに基づく支援解放・EP閾値・通常スキル・攻撃使用を組にする。変更前置の全状態と乱数を照合し、後半の意図を手番・位相で対応させ合法修復する。対応キーを状態同値とは扱わない。受益者ENDの感度条件は実験中だけ切り替え、既定エンジンは変更しない |
| `exp36_parametric_hp.py` | HPを参照しない固定方針の攻撃列から、単体敵のHP別撃破時刻を逆算。適用条件・浮動小数点境界・複数敵の反例を検査 |
| `inverse_burst_search.py` / `exp37_inverse_burst.py` | EP・固有資源・SPから必殺連携を提案し、資源フィルター有無と既存方式を実編成AV500で比較。撃破条件全体の逆算や証明用枝刈りではない。結果は `docs/ANALYTIC_COMBAT.md` |
| `saber_burst_model.py` / `buff_finisher.py` | 現在のバフ・敵状態からSaber必殺本体を純読取で計算し、自然な同一必殺窓の支援順序を局所エンジンで検算。全台本再生で状態・ログ・RNGを照合する実験用部品 |
| `exp38_buff_finisher.py` / `exp38_export_finishers.py` | バフ込み致死条件とHP別発動窓の逆算を検証し、改善した3台本を通常CSVへ再生出力。既定探索への組込みや全準備行動の最適化は未実施 |
| `online_buff_finisher.py` / `exp39_preparation.py` / `exp39_inspect.py` | 自然な必殺窓で致死連携を選ぶ実験用方針と、短い一回限りの準備変更の比較。局所問い合わせ数と通常戦闘数を別計上し、採用台本を通常再生、現在バフからの本体式も照合する。既定探索は変更しない |
| `exp40_compare_beam.py` | 準備試作と既存Score Aのビーム幅24／96を、同じ敵条件・38〜42評価および600評価で直接比較。編成依存と追加局所費用も報告する |
| `exp41_large_budget.py` / `exp41_summarize.py` | 共通の評価規約に沿って既存Score A/Bと方針＋台本修正を3,000戦上限で比較。開発・保留組の設定を固定し、実使用数・予算超過・通常再生を検証、最良台本のCSVを出力する |
| `bench.py` | **算法の統一評価**。入口と出口だけを決め、中身には踏み込まない。シナリオ台帳と算法の登録簿を持つ（§14-0） |
| `budget_search.py` | **予算固定の探索**。「AV予算 `T` 以内に倒せる台本があるか」を探す。許容的なフィルターで刈り、枝を散らす組は `--key`（`fingerprint` / `ep`）で選ぶ（§14-2） |
| `log_analyzer.py` | **1戦闘の診断用のGUI**（Summary / Detail / Chart / Buff の4タブ）。CSV だけを読み、`core/` も `analysis/` も import しない独立したツール。**層に属さないのでルート直下に置いてある**。N構成の横断比較は器が違うので扱わない |

`log_analyzer.py` を `analysis/` に入れないのは依存の形が違うため。
`analysis/` は `core/` に依存して**メモリ上の `BattleResult`** を読むが、
`log_analyzer.py` は**保存済みの CSV** だけを読み、matplotlib と tkinter を持つ。
指標層が描画の依存を引き込むと、器（台帳・sweep）から呼べなくなる。

### 文書 `docs/`

| ファイル | 責務 |
|---|---|
| `docs/ARCHITECTURE.md` | 本書。`check_architecture.py` が参照する |
| `docs/content/README.md` | コンテンツ仕様の索引とファイル分割規約 |
| `docs/content/SPEC_TEMPLATE.md` | キャラクター・光円錐・遺物・オーナメントを追加する時の仕様書テンプレート |
| `docs/content/characters/*.md` | キャラクターごとのキット・資源・状態仕様 |
| `docs/content/light_cones/*.md` | 光円錐ごとの基礎値・効果・状態仕様 |
| `docs/content/relics/*.md` | トンネル遺物セットごとの効果・状態仕様 |
| `docs/content/ornaments/*.md` | 次元界オーナメントごとの効果・状態仕様 |
| `docs/ULTIMATE_ORDER.md` | 必殺技の発動順の決め方 |
| `docs/BURST_CLOSURE.md` | 0行動値の閉包の仕様（v25） |
| `docs/ALGORITHM_INTERFACE.md` | **算法の書き方の指針**。`bench.py` に載せる形。新しい算法を書く前に読む |
| `docs/COMBAT_THEORY.md` | **一般理論と成立条件**。定義・公理・定理を、現行実装・観測・仮説と区別する。最初に読む |
| `docs/FRONTIER.md` | モデル化・直接求解の到達点と未検証部分。固定窓から任意局面、時間進行、準備との接続へ進む検証順序、および縮約・証明・汎用化の課題を整理 |
| `docs/MODEL.md` | この編成での実測値と、課題との対応表 |
| `docs/SEARCH500.md` | AV500の新規比較。仮説・否定的結果・組み合わせ探索・状態再開・最適性の保証範囲と再実行手順 |
| `docs/MECHANICS500.md` | ゲームの力学からのAV500検証。理論の反例、資源と行動順のログ、支援必殺の延期、力学による候補修復の成功・失敗と再実行手順 |
| `docs/SEARCH_ALTERNATIVES.md` | 木探索を前提にしないAV500比較。方針の直接最適化、完成行動列の修正、締切・HP積分の評価関数を同じ戦闘数で検証 |
| `docs/ANALYTIC_COMBAT.md` | 条件付きの式、制約ソルバー、HPからの撃破時刻逆算、資源条件からの連携提案を実装・検証。適用条件と否定的結果を記録 |
| `docs/CONSTRAINT_BUDGET.md` | 合成2人・500 AVの長時間求解、整数時間の期限判定、独立DPの最適解一致と通常再生。固定実編成の専用状態モデルへの設計案 |
| `docs/REAL_PARTY_MODEL.md` | 実4人・現装備・単体敵の数値状態モデルと全行動列の求解。2Mのモデル内最適性、12M／14Mの合法解、39条件の状態一致、完全探索の限界を記録 |
| `docs/SYMBOLIC_REAL_BURST.md` | 実4人の反応窓の制約求解。残HP2M／4MのSATと最小必殺回数、支援必須性、係数モードへの変換、射影・有理数近似の限界を記録 |
| `docs/SMOOTHING500.md` | AV500の平滑化比較。幅の固定・縮小、確率方針の勾配、Gaussian平滑化、整数化ペナルティと既存ビームを、適用範囲・実費用・再生可能な撃破AVとともに記録 |
| `docs/GRADIENT_VALIDATION.md` | 確率方針がビームに安定して勝てるかの追加検証。通常エンジンへの統一、複数seed・保留した敵配置・幅24を含む総予算比較、台本修正の寄与、各返却台本のログと再生を記録 |
| `docs/DECISION_VALUE.md` / `docs/DECISION_VALUE_RICH.md` | 少数の情報によるSaber必殺判断の教材・学習・未使用条件での検証。情報追加の比較、上位2手の確認、一度だけの変更による診断、失効バフの威力損失を記録 |
| `docs/BUFF_FINISHER.md` | バフ・弱体・位相を含む終盤の致死判定と、有限の準備方針からの逆算。必殺本体、同一窓、最速AVの条件を分けて検証 |
| `docs/PREPARATION_FINISHER.md` | バフ期限に基づく短い準備と致死判定の組合せ。準備単独では悪い候補の逆転例、最大20候補・8条件の成績と限界 |
| `docs/BEAM_FINISHER_COMPARISON.md` | 準備試作と既存ビームの直接比較。既定方針への改善と既存探索への優越性を区別し、編成変更時の固定依存を記録 |
| `docs/LARGE_BUDGET.md` | 共通の3,000戦上限でのScore A/B・方針＋台本修正の比較。幅と探索seedの逆転、予算超過、保留組、検算、適用範囲を記録 |
| `../_archive/solver_docs/` | 過去の Experiment 10件と Handoff 8件。実行時には参照せず、必要時だけ読む |
| `docs/ARCHITECTURE_v41.md` | v41の固定スナップショット。旧ターン処理の参照専用 |
| `../_archive/architecture_docs/ARCHITECTURE_v*.md` | 過去版の固定スナップショット |

`check_architecture.py` は `docs/ARCHITECTURE.md` を読む。
文書を動かしたら、あちらの `DOC` も直すこと。

`_legacy/` は過去の実装。**参照も更新もしない。**

---

## 3. 拡張してよい場所 / 触らない場所

### ✅ 自由に足してよい

| やりたいこと | 触る場所 |
|---|---|
| キャラを増やす | `characters/新キャラ_kit.py` を新規作成 → `characters/__init__.py` に1行 |
| 遺物セット・オーナメントを増やす | `gear/relic_sets.py` に定数追加 → `gear/__init__.py` に公開 |
| 状態を持つセット効果 | `gear/effects/` に新ファイル |
| 光円錐を増やす | `gear/light_cones.py` |
| 厳選値のパターンを増やす | `gear/data/relic_stats.json` の `builds`（**コードは触らない**） |
| 回帰ケースを増やす | `regression.py` の `CASES` |
| 行動方針のバリエーション | `characters/*_variants.py` |
| 探索対象のキャラを増やす | `characters/plan_options.py` の `LEGAL_OPTIONS` に1行 |
| 診断量の指標を増やす | `analysis/metrics.py` の `BattleMetrics` にフィールド追加 → `compute_metrics` で埋める（§12） |

### ⚠️ 慎重に。既存の全キャラに波及する

| 場所 | 注意点 |
|---|---|
| `core/stats.py` の `Stats` フィールド追加 | 追加自体は安全（既定値0）。ただし `damage.py` で消費しないと効かない |
| `core/damage.py` の計算式 | 全キャラの数値が動く。回帰の指紋が必ず変わる。ただし**係数をローカルに束ねて同じ順序で掛け直すだけ**なら結果は不変で、`compare` の一致がその証明になる（`dmg_coeffs` の記録はこの方法で入れてある） |
| `core/context.py` の新メソッド | 追加は安全。既存メソッドのシグネチャ変更は全キット確認が必要 |
| `core/stats.py` の `Stats` にフィールド追加 | 追加自体は安全（既定値0、宣言順に足せばよい）。ただし **`init=False` にしないこと**（§13）|
| `LOG_FIELDS` の列追加 | 書き出す側（`simulation.LOG_FIELDS`）と席を用意する側（`context.reserve_row`）の両方を直す。片方だけだと `csv.DictWriter` が書き出しの瞬間に例外を出す。回帰の指紋は既存の列だけを見ているので、**純粋な列追加なら指紋は変わらない**（§8） |
| `analysis.rank_key` の順序 | 目的関数そのもの。変えると探索の答えが変わる。**枝刈りが成立する条件（§11）を必ず確かめ直すこと**。単調性の向きと最適化の向きが逆でなければ、下界は下界でなくなる |

### ⛔ 触らない。壊すと静かに壊れる

以下は**過去に実際に事故が起きた箇所**。理由を理解せずに変えないこと。

**行動中の必殺技と追加攻撃は、行動が閉じるまで実行しない**（`core/context.py`）
EP変化は `notify_energy_changed` でキャラ固有フックだけを通知し、必殺技の発動判定は行わない。
追加攻撃は `follow_up_attack` で `_pending_follow_ups` に積むだけにする。
主行動を `record_action` で完全に閉じた後、ターンランナーが反応位相を開いて解決する。
全体攻撃やバウンドが複数ヒットに分かれていても、その途中へ別行動が割り込むことはない。

**反応窓はターンランナーだけが開く**（`core/simulation.py`）
`_run_reaction_phase` が位相を `REACTION` に進め、`resolve_reactions` を呼ぶ唯一の入口である。
味方の主行動前だけは `resolve_ultimates` で必殺技だけを解決する。
EP操作、`record_action`、各キットから反応解決を直接呼んではならない。
`check_architecture.py` の「必殺技判定の呼び出し口」がこの入口数を監視する。

**EPを動かすときは `ctx` を渡す**（`core/energy.py`）
`gain_energy` / `add_energy_flat` は `ctx` を渡されたときだけ `on_energy_changed` を発火する。
渡し忘れると、EPの増加を条件にする効果（セイバーの即行動のエッジ判定など。
条件の詳細は `docs/content/characters/saber.md` §4）が
取りこぼされる。例外も出ず、ログ上は「条件が成立しているのに動かない」だけに見える。
かつて行動によるEP回復で通知が飛ばず、セイバーが79AV待たされていた。
`grant_energy` は内部で自前に通知するので、`ctx` を重ねて渡さないこと。

**複数対象のループは毎回生存を確かめる**（各キット）
`targets` を先に固定して回すと、途中の撃破で連鎖が起きたときに
倒れた敵をそのまま殴ってしまう。`deal_damage` 側が実ダメージは弾くが、
キットが `damages` に積んだ幻のダメージは `AttackResult.total_damage` に混ざり、
それを参照する効果（トリビーのE1）の基数を水増しする。
ループの先頭で `if not t.alive: continue` を入れ、
実際に命中した敵だけを `targets` と `damages` に積むこと。
同じ対象に複数回当てるループ（トリビーの付加ダメージ）も、
倒れた時点で `break` すること。

**`begin_action` / `record_action` の対応と席の予約**（`core/context.py`）
`begin_action` はログ上の席を予約してから行動を始める。この順序が
「追加攻撃が親の行動より前に記録される」逆転を防いでいる。
`record_action` を経ずに `rows` へ直接 append しないこと。
副作用の行（弱点撃破など）は `ctx.reserve_row()` を使う。

**`deal_damage` の `attacker` 引数**（`core/context.py`）
撃破ボーナス EP の帰属に使う。**省略すると誰も EP を得られない。**
かつてはログを遡って撃破者を推定していたが、とどめを刺した行動の行は
その時点でまだ書かれていないため、本人には構造的に辿り着けなかった。
新しく `deal_damage` を呼ぶときは必ず `attacker=` を渡すこと。

**`_grant_defeat_energy`**（`core/context.py`）
ログを読まない。`target.custom_state["last_attacker"]` だけを見る。
ログを判定材料に戻さないこと（表示の都合が挙動に影響するようになる）。

**`Party.gain_sp` と行動自身の SP 消費の順序**
SP は上限5で頭打ちになる。ボーナス SP を**自分の消費より前**に与えると
上限に当たって切り捨てられ、収支が合わなくなる。
「消費してから付与」の順を守ること（`saber_skill` が実例）。

**`core/` からコンテンツ層への import**
一方向の依存を壊す。循環 import と、エンジンの汎用性の喪失に直結する。

---

## 4. 命名規則と構造

### ファイル名

| 種類 | 規則 | 例 |
|---|---|---|
| キャラのキット | `{英語名の小文字スネーク}_kit.py` | `saber_kit.py` `mortenax_blade_kit.py` |
| 行動方針バリエーション | `{キャラ名}_variants.py` | `saber_variants.py` |
| 状態を持つ装備効果 | `gear/effects/{セット名}.py` | `scholar.py` |

### キット内の識別子

キャラ名を接頭辞にする。1ファイル内で完結する補助関数は `_` 始まり。

```python
MULT_SKILL_MAIN = 1.20        # 定数は大文字。倍率は MULT_、削靭は TOUGHNESS_
TOUGHNESS_SKILL_MAIN = 20
E2_DEF_IGNORE_PER_CORE = 0.01 # 星魂は E{n}_、昇格は A{n}_ を接頭辞に

def saber_skill(actor, ctx): ...          # 行動・フックは {キャラ名}_{キー名}
def saber_on_ally_ultimate(actor, ctx): ...
def _add_core(actor, amount, ctx=None): ... # 内部ヘルパは _ 始まり

def saber(relics=None, ornament=None, light_cone=None, substats=None,
          action_policy=None, ultimate_trigger_policy=None,
          eidolon=6, use_technique=False) -> Character: ...
```

**ファクトリの引数順は4キャラで統一されている。** 新キャラも同じ順に揃えること。

### キット辞書のキー

`build_character(kit={...})` に渡す辞書。**キーは固定語彙**で、勝手に増やせない
（エンジンがこの名前で探すため）。

**行動**（`action_policy` が返す文字列と対応）

| キー | 意味 |
|---|---|
| `basic` | 通常攻撃 |
| `skill` | 戦闘スキル |
| `ultimate` | 必殺技 |
| `enhanced_basic` | 強化通常攻撃 |
| `memosprite_skill` | 記憶の精霊の主行動 |

`forced_action` を登録したキットは、主行動をその方針で自動決定する。
その主行動では台本の行動選択を呼ばない。

**フック**（`fire_hooks` が呼ぶ）

| キー | 呼ばれる場面 | 追加引数 |
|---|---|---|
| `on_battle_start` | 戦闘開始時（初期EP充填の**後**） | — |
| `on_technique` | 戦闘開始時（`on_battle_start` の後）。`use_technique=True` のときだけ | — |
| `on_wave_start` | 各ウェーブ開始時 | — |
| `on_turn_start` | 自分のターン開始時 | — |
| `on_ally_turn_start` | 味方のターン開始時 | `ally=` |
| `on_ally_action` | 味方の主行動・必殺技・追加攻撃の解決前（自分自身も含む）。連携追加攻撃では省略 | `actor_unit=`, `action=` |
| `on_ally_before_attack` | 味方が攻撃する時。攻撃行動ごとに一度、ダメージ計算前に通知 | `attacker=`, `action=` |
| `on_ally_attack` | 味方が攻撃した後 | `attack=`（`AttackResult`） |
| `on_ally_damage` | 味方が敵にダメージを与えた後。付加・確定ダメージも含む | `attacker=`, `target=`, `amount=`, `types=` |
| `on_before_heal_received` | 自身が治癒を受ける時。満タンの対象にも発火 | `source=` |
| `on_before_heal` | 治癒を行う時。受け手への通知後に味方へ通知 | `source=`, `target=` |
| `on_before_shield_received` | 自身がバリアを受ける時 | `source=` |
| `on_before_shield` | バリアを付与する時。受け手への通知後に味方へ通知 | `source=`, `target=` |
| `on_before_memosprite_summoned` | 記憶の精霊が登場する時。場に置いた直後、登場後の通知に先立って本人に発火 | — |
| `on_memosprite_summoned` | 記憶の精霊の登場後。精霊を含む味方へ通知 | `sprite=` |
| `on_before_memosprite_dismissed` | 記憶の精霊が退場する時。行動順・味方リストから外す前に本人に発火 | — |
| `on_memosprite_dismissed` | 記憶の精霊の退場後。退場ユニット自身と場に残った味方へ通知 | `sprite=` |
| `on_before_ultimate` | 自分の必殺技発動時（EP消費後・効果の解決前） | `consumed_energy=` |
| `on_ally_before_ultimate` | 味方の必殺技発動時（自分自身も含む）。EP消費後・効果の解決前 | `caster=`, `consumed_energy=` |
| `on_ally_ultimate` | 味方が必殺技を発動した後（自分自身も含む） | `caster=` |
| `on_after_ultimate` | 自分の必殺技の後 | — |
| `on_after_follow_up` | 自分の追加攻撃の記録と攻撃通知の後 | `action=` |
| `on_damaged` | 被弾時 | — |
| `on_energy_changed` | EP が変化した時 | — |
| `on_ally_energy_recovered` | 味方がEPを回復した後。回復効率と上限を適用した実増加量を編成メンバーに通知する。保持済みEPの移動では発火しない | `ally=`, `amount=` |
| `on_weakness_break` | 自分が弱点撃破した時 | `target=` |
| `on_debuff_inflicted` | 自分が敵に効果を付与した後（`Buff.source`、無ければ `Buff.owner` が自分のもの） | `target=`, `buff=` |
| `on_before_knocked_out` | 戦闘不能になる直前。ここでHPを1以上に戻すと倒れない | — |
| `on_knocked_out` | 戦闘不能が確定した後 | — |

**その他**

| キー | 意味 |
|---|---|
| `modify_damage_types` | ダメージ種別を書き換える（「味方の必殺技を追加攻撃と見なす」など） |
| `crit_dmg_vs_target` | 攻撃者のフック。`target=`, `types=` を受け、その相手にだけ乗る会心ダメージを返す（「防御力ダウン状態の敵への会心ダメージ+28%」など） |

装備側（`RelicSet.hooks` / `LightCone.hooks`）も**同じ語彙**を使う。
`collect_hooks` がキット → 装備の順に集め、登録順に全て呼ぶ。
同じフック名を複数の提供元が持ってよい。

攻撃が参照するステータスを取得する前に `ctx.notify_before_attack(actor, action)` を呼ぶ。
行動の中で複数回呼んでも初回だけ発火する。明示的な呼び出しがない場合は、主ダメージ種別の
最初の `ctx.compute_damage` または `ctx.deal_damage` で通知する。治癒とバリアには
`ctx.heal` と `ctx.grant_shield` を使い、ターン開始の反応などでは `source=` で付与者を指定する。

### 記憶の精霊

- `ctx.summon_memosprite` に召喚者とキットで決めた最大HP・速度を渡す。精霊は
  `ctx.allies` に登場し、`Party.members` は編成順の味方キャラのみを保持する。
  編成枠、最大EPによる判定、キャラ限定の対象選択は `Party.members` を参照する。
- HP・速度・行動値・バフを個別に持つ。HPと速度以外のステータスは召喚者の装備・バフを共有し、
  自身のバフを加える。各ユニットに独立して配布する効果には `share_with_memosprites=False` を
  指定し、召喚者経由の二重適用を防ぐ。EPを持たず、精霊の主行動はSPを増減しない。
- `takes_turns=False` の間は行動順から外れ、行動値は凍結する。行動できる精霊は味方キャラの後に
  召喚順で候補に入り、敵とカウントダウンも含めて既存のタイブレーク規則を使う。
  追加攻撃と必殺技の反応キュー、ターン開始・終了のバフ減算にも共通処理を使う。
- 精霊は味方ターン開始・行動・攻撃の通知に参加し、敵の攻撃対象になる。
  HPが0になった時、召喚者が戦闘不能になった時、または `ctx.dismiss_memosprite` を呼んだ時に
  退場し、行動順と対象候補から外れる。退場した精霊自身への通知後にバフを消す。
- `blocks_ally_advance` を持つキャラとその精霊は他の味方を前倒しできない。
  パッシブなど、行動の主体と効果の付与者が異なる前倒しでは `source=` を明示する。
- `action_restriction` は行動制限系デバフの解除対象を示す。バリアの残量は `Buff.shield` に保持し、
  バフの残りターンで管理する。被弾前に吸収量を計算し、使い切ったバリアを取り除く。
- `ctx.immediate_action` は行動値を0（APを閾値）に設定する。次の手番は通常ターンとして進む。
  `ctx.advance_action` は基礎行動値に割合を掛けた量だけ残り行動値を減らす。
- `Buff.stat_formula` は現在の戦況を参照して層あたりの `Stats` を返す。状態・乱数を変更せず、
  自身が参照元に掛かる効果は `effective_stats(..., exclude_buff=...)` で計算から外す。
- `Buff.damage_trigger` は保持者が敵にダメージを与えた後、撃破を確定する前にヒットごとに呼ばれる。
  引数は `(buff, ctx, attacker, target, amount, types)`。追加で発生させるダメージが
  再びこの処理を呼ぶ場合、効果が対象とするダメージ種別で連鎖を制御する。

### バフの規約

#### ターン状態機械

原作におけるターンとバフ減算の一般則は `docs/COMBAT_THEORY.md` §0 を正本とする。
要点は、戦闘中の演算が常にシステム・味方・敵・カウントダウンの
いずれかのターンに所属し、ターン間では行動点の加算しか行わないことである。
召喚物の手番は味方ターンとして扱い、専用のターン種別を設けない。

エンジンは `TurnKind` / `TurnPhase` / `TurnState` でこの位相を明示する。
`TurnKind` は `SYSTEM`・`ALLY`・`ENEMY`・`COUNTDOWN` の4種で、召喚物専用の種別はない。
各ログ行には `turn_id`・`turn_kind`・`turn_owner`・`turn_phase` を記録する。

- 戦闘開始とウェーブ開始はシステムターンで処理し、通常のバフ減算を行わない。
- 味方ターンは開始時減算、開始フック、行動前必殺、本行動、反応、終了時減算の順で進む。
- 敵ターンは行動前必殺を持たず、本行動、反応、終了時減算の順で進む。
- カウントダウン満了もカウントダウンターンの本体として処理し、その後に反応窓を開く。
- 追加攻撃はキューへ積み、反応位相で「追加攻撃を先に、次に必殺技」を反復する。
- EP変化と `record_action` は反応窓を直接開かない。
- 終了時バフ減算は反応をすべて解決した後に行う。

```python
Buff(
    name="Saber_crown_skill",   # 表示名かつ同一性。{キャラ名}_{効果名}
    duration=2,                 # 残りターン。恒久は PERMANENT
    stacks=1,                   # 1つの残りターンを共有する層
    stats=Stats(crit_dmg=0.5),  # 数値効果。持たないなら None
    tick_timing="turn_end",     # turn_start / turn_end
    owner=actor,                # 残りターンを減らす主体。None なら保持者自身
    source=None,                # 付与者（付与通知の宛先）。None なら owner を使う
    counts_applied_turn=False,  # True なら付与ターンの終了時にも減算
    fresh=False,                # 付与ターンの間、エンジンが True にする
)
```

敵自身のターンで減るデバフ（`owner=None`）を味方が付けるときは、`source=付与者` を
渡す。`owner` だけだと付与の通知（`on_debuff_inflicted`）が届かない。例: 千冶・刃の「修羅の炎」。

**判断の分かれ目**

| 状況 | どうするか |
|---|---|
| 1つの効果が複数ステータスを配る | **1つの Buff にまとめる**。`stats` に全部入れる。分割しない |
| 層ごとに独立した持続時間を持つ | `ctx.apply_buff` で**別の Buff として複数持たせる**。`stacks` に畳まない |
| 層が1つの持続時間を共有する | `stacks` を使う |
| 数値を持たず層数だけ数える（炉心共鳴・チャージ） | `stats=None`。派生する数値効果は**別の Buff** として貼り直す |
| 状態フラグ（結界の有無など） | `stats=None` の Buff にして `has_buff(unit, name)` で判定 |
| かけ直すと持続時間が更新される | `ctx.refresh_buff`（同名を消してから貼る） |

**原作上の同一状態は1つの `Buff` にする。** 同じアイコン・同じ状態名・同じ残りターンを
共有する数値は、条件分岐で増加量が変わっても1つの `stats` に合算する。
再発動で累積すると原作本文に明記されていない限り、同名状態は `refresh_buff` で更新し、
`apply_buff` による暗黙の加算を使わない。独立した層または独立した継続時間が
明記された効果だけを複数 `Buff` として保持してよい。

各コンテンツは `docs/content/SPEC_TEMPLATE.md` の状態表を持ち、少なくとも
**発動条件・保持者・効果・再付与・最大層・継続・減算主体・減算時点・終了条件**を記す。
「最初の減算」は別変数にしない。保持者、`tick_timing`、付与イベントとイベント順から
一意に決める。ターン以外のイベントで消費する状態は、継続・減算主体・減算時点を `―` とし、
終了条件に消費イベントを書く。

v37 の監査で見つかった既存コードとの差異は各個別仕様の「実装との差異」に記録する。
仕様書は誤実装を追認しない。挙動を直す時は個別の承認と回帰基準の更新を行う。

**敵のデバフも同じ `Buff` と同じ `Stats` を使う。** 防御ダウン・脆弱・耐性ダウンは
すべて `Stats` のフィールド（`def_pct` `dmg_taken_pct` `res_all` `toughness_taken_pct`）。
`EnemyStats` に残っているのは、バフで動かない固有値だけ（`level` `max_toughness`
`weaknesses` `res`）。

**上限を持つ層数効果**は、層数を持つ Buff と、上限を適用した派生 Buff に分ける。
同じ層数から上限の違う複数の効果が出るため（例: 炉心共鳴は会心ダメが8層上限、
防御無視が15層上限）。`Buff` 自体に上限を持たせないこと。

### デバフの付着判定

確率で付くデバフは `ctx.try_inflict_debuff(source, target, buff, base_chance)` を通す。
確率の式をここに集約するため、各キット・各装備で乱数を引かないこと。

```
実効確率 = 基礎確率 × (1 + 付与側の効果命中) × (1 - 受け手の効果抵抗)
```

0〜1で頭打ち。付着したら `True` を返すので、成功時だけ別の効果を乗せる分岐が書ける。
確率が1.0でも必ず乱数を1つ消費する（重畳や効果命中を変えて比較したときに
乱数列の長さが揃い、付着以外の差が混ざらないようにするため）。

**「既に付いているなら判定しない」は呼び出し側の責任。** 効果ごとに
かけ直しの可否が違うので、`has_buff` を見てから呼ぶこと。

**防御ダウンは `Stats(def_pct=マイナス値)` で入れる。**
`damage.py` が `def_reduction = def_ignore - mods.def_pct` として引くため、
プラスで入れると防御アップになる。

### 被ダメージ軽減は乗算で重なる

`Stats` は全フィールドを加算で合成するが、被ダメージ軽減だけは例外。
HSR では発生源ごとの乗算なので、`damage_taken_multiplier(unit)` が
発生源ごとに `(1 - 軽減率)` を掛け合わせる。

```
秘技の90%軽減 + 昇格4の50%軽減 = (1-0.9) × (1-0.5) = 残り5%
                                （加算だと -40% になり回復してしまう）
```

**`effective_stats(unit).dmg_reduction` を直接引き算しないこと。**
発生源が1つのうちは同じ結果になるので、壊れても気づきにくい。

### ヘイト（狙われやすさ）

敵は味方の**ヘイト値の比**で攻撃対象を選ぶ。

```
実効ヘイト = base_aggro × (1 + aggro_pct)      current_aggro(unit)
```

`base_aggro` はキャラ素の値のレイヤー（`character_layer`）に置く。
**0 は「未指定」と見なして `DEFAULT_AGGRO`（100）を使う。**
既定値0をそのまま重みにすると「絶対に狙われないキャラ」になり、
新しいキットで書き忘れたときに例外も出ずに挙動だけ壊れるため。

一時的な上昇はバフの `aggro_pct` で表す（例: 結界中の Mortenax Blade は
`aggro_pct=13.0` で 100 × 14 = 1400）。

### 挑発

挑発された敵は、挑発したキャラを**必ず**狙う。ヘイト値の抽選より優先される。

`Buff` は相手を指す欄を持たないので、2つに分けて持つ。

| 何を | どこに |
|---|---|
| 継続ターン | `Buff(name=TAUNT_SOURCE, stats=None)` |
| 誰に挑発されたか | `enemy.custom_state[TAUNT_KEY]` |

継続ターンは**挑発された敵自身のターン終了時**に減る（`owner=None`）。
バフが切れていれば `custom_state` は見ないので、残っていても害は無い。
付与は `ctx.taunt(enemy, character, turns=1)` を通すこと。

### ステータスのレイヤー

`StatSources` は6層。バフを乗せる前の基礎値をこの順で合計する。

```
character → traces → light_cone → relics → ornament → substats
```

キャラ素の値、軌跡、光円錐、遺物セット、オーナメント、厳選値。
`substats` レイヤーに `gear/data/relic_stats.json` 由来の値が入る。

### 厳選値のプロパティ名

`gear/data/relic_stats.json` のキーは **HSR の内部プロパティ名**
（`CriticalDamageBase` `AttackAddedRatio` など。Enka.Network の API が返すものと同じ）。
`Stats` のフィールド名との対応は同ファイルの `stat_map` が持つ。
新しいステータスを扱うときは `stat_map` に追記すること。

### ログの列

`LOG_FIELDS`（`core/simulation.py`）が CSV の列とその順序を決める。
列名の一覧は2つに分かれている。

| 定数 | 場所 | 中身 |
|---|---|---|
| `LOG_BASE_FIELDS` | `simulation.py` | 「何が起きたか」を追う最小限の10列 |
| `LOG_DETAIL_FIELDS` | `entities.py` | 最適化のための23列。4つの群に分かれる |

詳細列の4群:

| 群 | 列 | いつ埋まるか |
|---|---|---|
| `BUFF_SNAPSHOT_FIELDS` | `ally_buffs` `enemy_buffs` | 全行 |
| `STATE_SNAPSHOT_FIELDS` | `ally_hp` `enemy_state` | 全行 |
| `ACTION_DETAIL_FIELDS` | `dmg_coeffs` `toughness_dealt` `broke` `debuff_rolls` `healing` `sp_delta` | 行動の行だけ |
| `ACTOR_STAT_FIELDS` | `actor_*`（13列） | `Character` が行動者の行だけ |

詳細列の名前だけ `entities.py` にあるのは、**席を用意する `context.reserve_row` と
共有するため**。`simulation.py` は `context.py` を import するので逆流できない。
2箇所がずれていないことは `check_architecture.py` の「ログ列の定義」が検査する。

**基本の10列**

| 列 | 内容 |
|---|---|
| `elapsed_av` | その行の時点の経過行動値 |
| `depth` | 行動の入れ子の深さ。0＝通常の行動、1以上＝その行動から生えた追撃など |
| `actor` `action` `target` | 行動者・行動種別・対象（対象は `damage` と同じ並び） |
| `buffs_received` | **行動者だけ**のバフ |
| `damage` `extra_damage` | 本体ダメージと、付加・確定・持続（`対象:数値(種別)`） |
| `action_label` | キットが `ctx.label_action` で付けた任意の表示名 |
| `sp_after` `energy_after` | その時点の共有SPと、行動者のEP（敵は空欄） |

**詳細の23列**

| 列 | 内容 |
|---|---|
| `ally_buffs` | 全味方のバフ。`名前[バフ,…]` を `\|` で連結。倒れた味方も残す |
| `enemy_buffs` | 生存中の敵のバフ・デバフ。書式は同じ |
| `ally_hp` | 全味方の `名前[残り/最大]`。倒れていれば `,ko` |
| `enemy_state` | 全敵の `名前[hp=,tough=現在/最大,broken=]`。倒した敵は `,dead` |
| `dmg_coeffs` | ダメージ係数の内訳。`crit=,boost=,def=,res=,vuln=,broken=` |
| `toughness_dealt` `broke` | その行動で削った靭性の合計と、撃破した敵の名前 |
| `debuff_rolls` | 付着判定の記録。`バフ名:hit` / `バフ名:miss` |
| `healing` | その行動での回復量。`対象:数値`。**溢れた分は含まない** |
| `sp_delta` | その行動でのSPの増減（消費とボーナスの差し引き） |
| `actor_hp_cur` `actor_hp_max` `actor_atk` `actor_def` `actor_spd` | 行動者の最終値 |
| `actor_crit_rate` `actor_crit_dmg` `actor_dmg_pct` `actor_energy_regen` `actor_break_effect` `actor_effect_hit` `actor_effect_res` | 行動者の実効値 |
| `actor_stats_extra` | 上に入らない0でない実効ステータス（`名前=値` のカンマ区切り） |

**`dmg_coeffs` はその行動で最もダメージが大きかった1ヒットの係数**。
全ヒットを残すと全体攻撃で列が壊れるほど長くなるため。
`damage.compute_damage` が `ctx.record_damage_coeffs` へ報告する。
確定ダメージは係数を一切通らないので記録されない。
敵の攻撃は `compute_damage` を通らないため、被ダメージ倍率だけを `taken_mult=` として載せる。

**行動の集計（`ACTION_DETAIL_FIELDS`）は入れ子を汚さない。**
`begin_action` が集計の器を退避して新しくし、`finish_action` が書き戻して戻す。
必殺技の中で出た追撃は、自分の削靭・回復だけを自分の行に持つ。

バフ1個の書式は3列とも同じ（`名前x層数(残りターン)`、恒久は `∞`）。
`ally_buffs` の中身は `buffs_received` と重複するが、既存の列は残してある。

**行動者ステータスは `Character` の行にしか出ない。** 敵の行や
ウェーブ開始・弱点撃破の行は空欄になる。`Enemy` は `stat_sources` を持たず、
`effective_stats` がデバフ分しか返さないので、数値を書くと「防御力0」に見えるため。

詳細列を埋めるのは `ctx.snapshot_buffs()` `ctx.snapshot_state()`
`ctx.snapshot_actor_stats(unit)` と、行動の集計（`format_action_detail`）。
いずれも読むだけで、状態も乱数も触らない（§6-5）。
集計を溜める関門は `reduce_toughness` `_weakness_break` `try_inflict_debuff` `heal`
`record_damage_coeffs` の5つで、**すべて `core/` の中で閉じている**。
新しい観測を足すときも、キットに記録処理を書かないこと。
**各行は、その行動が閉じた時点の状態を記録する。**
本行動の行を後続の反応や終了時バフ減算で上書きしてはならない。
同じ `turn_id` の行を `turn_phase` 順に読むことで、本行動・追加攻撃・必殺技の境界を追える。

### EP変化と必殺技の判定

**EP変化の通知と、必殺技を発動できる位相を分離する。**

```
gain_energy / add_energy_flat / grant_energy
        └─→ notify_energy_changed ─→ on_energy_changed フック

ターンランナー ─→ 行動前必殺窓 / 反応位相
                  └─→ 満タンの生存キャラを集め、発動者を選ぶ
```

EPを動かす関数はすべて `notify_energy_changed` を通るので、
**`ctx` さえ渡していればEP変化を条件にする効果は必ず通知される。**
ただし通知は必殺技を即時発動しない。満タン状態は次の正規の必殺窓まで保持される。

必殺窓は `simulation.py` のターンランナーだけが開く。
味方の行動前は `resolve_ultimates`、本行動後およびシステム・敵・カウントダウンの
反応位相は `_run_reaction_phase` 経由の `resolve_reactions` を使う。
`notify_energy_changed`・`record_action`・キットから直接呼び出してはならない。

**倒れているキャラは撃たない。** 候補収集は常に `alive` と満タンの両方を見る。

**戦闘開始シーケンスの途中では発動しない。** `BattleContext.battle_started` が
`False` の間、反応解決は何もしない。`run_simulation` は秘技まで済ませてから
これを立て、システムターンの反応位相を開く（§7）。これが無いと、`on_battle_start` でEPが満タンになったキャラが
**秘技より前に**必殺技を撃ってしまう。

### 乱数

`ctx.rng(STREAM_名)` で取る。ストリームを分けているのは、
片方の乱数消費がもう片方に影響しないようにするため。

| ストリーム | 用途 |
|---|---|
| `STREAM_CRIT` | 会心判定 |
| `STREAM_ENEMY` | 敵の対象選択 |
| `STREAM_TARGET` | 味方の対象選択 |
| `STREAM_GEAR` | 光円錐・遺物の抽選 |
| `STREAM_DEBUFF` | デバフの付着判定（`ctx.try_inflict_debuff`） |

会心は `SimSettings(crit_mode=...)` で期待値（`CRIT_EXPECTED`）と
乱数（`CRIT_RANDOM`）を切り替える。**回帰は期待値モードで固定する。**

---

## 5. 新しいキャラを追加する手順

1. `characters/新キャラ_kit.py` を作る。既存キットを雛形にする
   （HP参照なら `tribbie_kit.py`、攻撃力参照なら `saber_kit.py`）
2. 倍率・削靭値・星魂の定数を先に並べる
3. 行動関数（`basic` / `skill` / `ultimate`）を書く
   - ダメージは `ctx.compute_damage(...)` → `ctx.deal_damage(..., attacker=actor)`
   - 削靭は `ctx.reduce_toughness(target, 値, actor)`
   - 戻り値は `(targets, damages)`
4. フックと行動方針を書く
5. ファクトリを書く。引数順は §4 に従う
6. `characters/__init__.py` に import と `__all__` を追加
7. `regression.py` の `CASES` にこのキャラを含む編成を追加
8. §8 の手順で検証

**エンジンには一切触れないこと。** 触る必要が出たら、それは
`BattleContext` に汎用メソッドが足りていないというサイン。
キャラ固有の分岐をエンジンに書くのではなく、汎用的な機能として追加する。

---

## 6. 不変条件

壊れても例外が出ないため、気づきにくいもの。

1. **`core/` はコンテンツ層と分析層を import しない**
2. **`begin_action` と `record_action` は必ず対で呼ばれる**
   間に `return` を挟まない。挟むと予約した席が空のまま残る
3. **`deal_damage` には常に `attacker=` を渡す**
   付加・確定ダメージは**引き金になった攻撃の攻撃者**を渡す。
   効果の持ち主ではない（トリビーの結界がセイバーの攻撃で発生したなら `attacker` はセイバー）
4. **ボーナス SP の付与は、その行動自身の消費より後**
5. **ログは観測専用**。`ctx.rows` を読んで挙動を決めない。
   ログのために呼ぶ関数（`snapshot_buffs` `snapshot_actor_stats` `effective_stats`）は
   状態を変えず、乱数も消費しないこと
6. **`LOG_FIELDS` と `reserve_row` のキーは一致する**
   ずれると CSV の書き出しで例外になる（`check_architecture.py` が検査する）
7. **同じ効果は1つの Buff**。`name` の前置き一致で消す実装を書かない
8. **回帰は決定的**。同じ入力で同じログが出ること
9. **反応窓はターンランナーだけが開く**（§4）。
   EP通知・行動記録・キットから直接開くと、行動途中への割り込みと決定点の水増しが起きる
10. **`analysis/` は `core/` しか import しない**（§12）。
    コンテンツ層を見ると台帳の列が編成ごとに変わる。
    matplotlib / tkinter を持つと器から呼べなくなる
11. **`Stats` のフィールドに代入しない。`StatSources` の凍結を外さない**（§13）。
    どちらも高速化の前提で、破ると値が黙って変わる

---

## 7. 戦闘開始シーケンス

`run_simulation` は、ターンループを回す前に決まった順で戦闘開始処理を行う。
**この順序に意味がある。** 特に初期EPとキャラ固有のEP調整の前後関係は挙動を変える。

```
1. 全ユニットの行動値 = 0
2. 初期EP充填     : 全味方を max_energy × initial_energy_ratio まで引き上げる
3. on_battle_start : キャラ固有の戦闘開始処理（炉心共鳴+1、湖の祝福の60%判定 など）
4. on_technique    : use_technique=True のキャラだけ
5. battle_started = True → システムターンの反応位相 : 開始時点でEPが満タンなら必殺技を発動
```

**手順5より前は反応解決が何もしない**（`ctx.battle_started` が `False`）。
手順3・4でEPが動いても発動しないので、秘技が必殺技に先を越されることがない。
`initial_energy_ratio` を1.0にすると全員が満タンで始まるため、この門が無いと
`on_battle_start` の途中で必殺技が走り、秘技のバフが乗らなくなる。

**初期EP充填は `on_battle_start` より前**（手順2 → 手順3）。
先に一律 `initial_energy_ratio` まで底上げしてから、キャラ固有の調整がそれを上書きする。
例: セイバーの湖の祝福は「EPが60%未満なら60%まで回復」。既定の `initial_energy_ratio=0.5`
なら、まず50%まで充填され、その後の湖の祝福で60%へ引き上げられる。
逆順にすると、湖の祝福で60%にした後に50%充填のガードが効かず（既に上回っているので）
挙動は同じに見えるが、`initial_energy_ratio` を0.7などに上げたとき、
セイバーだけ湖の祝福で下がらない（60%へ引き下げない）ことを保証できなくなる。

**初期EPの充填は直接代入で行う。** `gain_energy` を通さない。
充填は「回復」ではなく初期状態の設定なので、回復効率を掛けず、`on_energy_changed` も
発火しない。手順2の時点では手順3がまだ走っておらず、EP変化を条件にする効果
（セイバーの即行動のエッジ判定など）は誰も武装していないため、通知しても拾う先が無い。
**既にそれ以上のEPを持つキャラは下げない**（`if c.energy < floor` のガード）。

`initial_energy_ratio` は `run_simulation` の引数（既定0.5）。
装備・行動方針と同じく最適化で振れる軸として扱う。0にすると充填しない。

---

## 8. 変更後の検証手順

```bash
python3 regression.py baseline.pkl save      # 変更前に基準を保存
# ... 変更 ...
python3 tests/test_content_buffs.py          # バフ再付与の4項目
python3 tests/test_action_order.py           # 負のAPと遅延の5項目
python3 regression.py baseline.pkl compare   # 全11ケース。一致または意図した差分を監査
python3 check_architecture.py                # 全13項目
python3 plan_search.py --verify              # 台本機構の5項目
python3 plan_search.py --width 0             # 任意の完全探索。5分を上限に性能を観測
python3 budget_search.py --verify             # 枝刈りの許容性
python3 budget_search.py --width 88 --key fingerprint
```

`compare` は最初の差分行を表示する。新規ケースは「新規」と表示され比較されない。

**指紋はログ行から決まった8列だけを選んで作る**（`fingerprint()` を見ること）。
`elapsed_av` `actor` `action` `target` `damage` `extra_damage` `sp_after` `energy_after` の8つ。
観測用の列をいくら足しても指紋は変わらないので、
**「列を足しただけで挙動は変えていない」ことを `compare` の全一致で証明できる。**
逆に、指紋に載せたい列が増えたときは `fingerprint()` 側も直すこと（基準は取り直しになる）。

**変更の種類ごとに、何を証明すべきか。**

| 変更の種類 | 期待する結果 | 証明の仕方 |
|---|---|---|
| リファクタリング（挙動を変えない） | 全ケース一致 | `compare` がそのまま通る |
| 表示だけの変更 | 表示以外の列が一致 | `buffs_received` を除いた列で比較 |
| ログの列を追加する（観測を増やすだけ） | 全ケース一致 | `compare` がそのまま通る |
| ログの並び替え | 行の集合が不変、順序だけ変化 | `Counter(前) == Counter(後)` かつ `AV列`が不変 |
| 意図的な挙動変更 | 差分が意図通り | 差分を1件ずつ説明できること。説明できない差分は別のバグ |

**大きな変更は段階に分ける。** 器の入れ替えと意味の変更を同時にやらない。
第1段階で「表示を変えずに内部構造だけ差し替え、指紋を完全一致させる」、
第2段階で「意味を変え、計算結果が不変であることを別途示す」。
問題が出たときにどちらの段階が原因か切り分けられる。

**基準ファイルは commit しない。** 変更のたびに取り直す前提の作業ファイル。
意図的な挙動変更では旧基準との差分を保存して説明した後、新しい正しい挙動で
`save` し直し、続く変更がその基準へ完全一致する状態に戻す。

---

## 9. 既知の未実装・積み残し

拡張するときに引っかかる可能性があるもの。

| 項目 | 状態 |
|---|---|
| デバフ機構（付着判定・効果命中） | `ctx.try_inflict_debuff` で実装済み（§4）。ただし敵の効果抵抗はバフ由来のぶんだけで、`EnemyStats` に固有値の枠が無い |
| デバフ耐性（種別ごとの抵抗） | 未実装。式の `(1 - 効果抵抗)` までしか無く、束縛・凍結といった種別別の抵抗が入らない |
| デバフの解除 | 未実装。`Buff` にバフとデバフを区別する印が無いので「デバフだけ消す」が書けない（Mortenax Blade の昇格2後半が保留になっている理由） |
| 秘技 | セイバー・トリビー・Mortenax Blade は実装済み。フォフォは未実装 |
| 撃破ダメージ | `reduce_toughness` は撃破状態にするだけで、ダメージを発生させない |
| 敵のダメージ計算 | `Enemy.flat_damage` の固定値。計算式が未実装。被ダメージ軽減だけは適用される。**防御力が一切効かない**ので、耐久の最適化では防御を軸から外すこと。効くのは最大HP・被ダメージ軽減・治癒量・ヘイトの4つ |
| 敵の火力の窓が狭い | 固定値ゆえに「無傷」と「全滅」の間が狭い。`hsr_sim.py` の敵は、味方の最低HPが2割台まで落ちて誰も倒れない水準に置いてある（§10） |
| `on_before_knocked_out` / `on_knocked_out` | 回帰ケース「倒れた味方」で戦闘不能の経路は通るようになったが、フックを持つキットが無いため実装の中身は未検証 |
| キャラの配置 | 未実装。「隣接」は先頭からの並び順で代用している |
| `CAPTAIN_4PC` の4セット効果 | 未実装（2セットの常時分のみ） |
| `mortenax_blade_enhanced_basic` | どの回帰ケースでも発火しない（`hp <= 1` の窓が狭い） |
| `ally_hp` / `enemy_state` の取り直し | **v21 で解決。** `_fill_log` に `snapshot_state()` を足し、`buffs_received` と参照時刻を揃えた。指紋は8列だけを見ているので回帰は全ケース一致のまま、詳細列が134行動いた |
| 台本探索の結果の保存 | `plan_search.py` は最良の台本を標準出力と `log/best_plan.csv` に出すだけ。台帳・N構成の横断比較は段階2の器で作る |
| `log_analyzer.py` の詳細列対応 | 未対応。新しい23列を読まずに素通りするだけなので壊れてはいない |
| N構成の横断比較 | 未実装。指標層（§12）が「1構成=1行」の材料を返すところまでは v21 で用意した。台帳と sweep は段階2 |


---

## 10. シナリオ設定の意図

`hsr_sim.py` と `regression.py` の敵の数値は、**測りたいものが測れる水準**に置いてある。
何となく決めた値ではないので、変えるときは何が測れなくなるかを確認すること。

### 敵のHPを有限にする

決着しない消耗戦にすると、被ダメージが回復量を上回るかどうかの線形なレースになり、
生死が二択になって中間が消える。実際、HPを1000万にした状態では
`flat_damage` 3000 で全員無傷、3500 で全滅と、耐久の差が出る窓が存在しなかった。

戦闘に地平線があると「倒し切るまで耐えられるか」という比較が成立し、
火力と耐久のトレードオフが目的関数に乗る。

**耐久を目的関数にも制約にも入れていないのは、これで足りるため。**
全滅すればその時点でダメージ出力が止まり、勝利は構造的に不可能になる。
順位付け（§12）は勝利を非勝利より必ず上に置くので、耐久を捨てた構成は
自動的に沈む。最適化は「倒し切るまで保つのに必要なだけ」の耐久を買う。
`ally_min_hp_ratio` を最大化しないのは、それをやると
「殴らずに耐える」方向へ寄って欲しいものと逆になるため。

### `flat_damage` の水準

| 用途 | 設定 | 状態 |
|---|---|---|
| `hsr_sim.py` | HP 200万 × 3体、`flat_damage=2500` | 勝利。味方の最低HPが22.7%（指標 `ally_min_hp_ratio` で実測） |
| `regression.py` の「耐久」ケース | HP 120万 × 3体、`flat_damage=800` | 勝利。最低HPが36.9%、回復が4回走る |
| `regression.py` のその他のケース | `flat_damage=400`（既定値） | 味方がほぼ削られない（最低HP 79%前後） |

**既定値の400は変えないこと。** 既存ケースの指紋がそのまま動かせなくなる。
耐久を見るケースだけが `flat_damage` を明示的に上げる。

窓は狭い。回帰の耐久ケースは 1200 に上げるとタイムアウトと戦闘不能に倒れ、
400 に下げると無傷に戻る。敵のダメージ計算式が入るまでは、この狭さは避けられない。

---

## 11. 台本探索（行動方針の最適化）

最終目的は「遺物・オーナメント・光円錐・パーティ・**行動方針**の最適化」。
そのうち行動方針は、**台本（行動列）そのものが成果物**であって、汎化するルールではない。
欲しいのは「その敵を倒す最小AVの手順」なので、ルール化せずに手順を直接探す。

方針を変えるだけで撃破AVは大きく動く。実測（`hsr_sim.py` の編成・敵 HP200万×3）:

```
各キットの既定方針                 140.6 AV
全員を素の default_action_policy   126.6 AV
探索で見つけた台本                  41.4 AV   ← 最適であることが証明済み
```

**キット既定が素の default より遅いことに注意。** かつては逆だったが、
v20 のEP判定漏れの修正で必殺技が正しいタイミングで出るようになり、
敵HPが下がったことで逆転した。いまの最適解は
「SPがあればスキル、必殺技は満タンになり次第すぐ撃つ」そのもので、
キット既定が遅いのは**セイバーが強化通常を待って必殺技を保留する**ため。
敵HPを上げれば保留の価値が戻るはずで、そこが段階4の主題になる。

### 決定点インデックス方式（`core/policies.Plan`）

エンジンは方針を2箇所からしか呼ばない。

```
actor.action_policy(actor, party, ctx)              通常ターンの行動選択
character.ultimate_trigger_policy(character, ctx)   必殺技の発動判定
```

**1つの `Plan` インスタンスをパーティ全員で共有する**と、
呼ばれた回数がそのまま「戦闘全体で何番目の判断か」になる。
台本はその番号の列であり、探索は「6番目の決定点だけ差し替える」と指定できる。

```python
plan = Plan(["basic", "skill", True, True], options_fn=action_options)
plan.attach(party)          # 全員の方針を差し替え、元の方針は保存する
run_simulation(party, enemies, ...)
plan.trace                  # 全決定点の記録（Decision の列）
```

**この方式のためにエンジンを改修する必要は無い。**
`ScriptedPlan` との違いは番号の振り方だけで、あちらはキャラごとに手順を進めるため、
「戦闘全体で N 番目の判断」を指定できない。両方を残してある。

| 概念 | 中身 |
|---|---|
| 決定点 | 方針が呼ばれた1回。`kind` は `"action"` か `"ultimate"` |
| 台本 | 決定点の番号順に並べた選択の列。行動なら文字列、必殺技なら真偽値 |
| fallback | 台本を使い切った先。既定は `KIT_DEFAULT`＝**そのキャラ本来の方針** |
| `trace` | 全決定点の記録。台本区間・fallback 区間の**両方**を残す |

**fallback を `default_action_policy` にしないこと。** 探索の使い方は
「prefix を台本で固定し、残りは通常どおり戦って最後まで走らせる」であり、
残りを素の方針にすると prefix の良し悪し以外の差が混ざる。
また `KIT_DEFAULT` だからこそ「空の台本＝キット既定と完全一致」が検証として成立する。

**台本の長さは固定ではない。** 必殺技の保留（`False`）を選ぶと、
次の正規の必殺窓が開いた時点で新しい決定点が生まれる。
決定点の総数は台本の中身によって変わる（既定方針では21個。うち2個はセイバーの保留由来）。

**台本に選べない手が書かれていたら `IllegalPlanChoice` を投げる。**
黙って合法手に丸めると、探索側のバグが「なぜか遅い台本」として結果に紛れ込む。

### 合法手はコンテンツ層が持つ（`characters/plan_options.py`）

**`core/` は kit の中身を知らないので、合法手を判定できない。**
`generic_action_options` が見られるのは「キットにキーがあるか」と「SPがあるか」だけで、
これは安全ではない。エンジンは不正な手を弾かないため、探索が不正な台本を
「速い台本」として拾ってしまう。

| 例 | なぜ汎用ルールで弾けないか |
|---|---|
| Mortenax Blade の戦闘スキル | `party.use_skill()` を呼ばない（SPを消費しない）ので `can_use_skill()` に掛からない。本来の条件は結界展開中かつ HP が1超 |
| セイバーの強化通常 | `saber_enhanced_basic` が `enhanced_basic_ready` を確認しない。呼べば通ってしまう |

そこで `Plan(options_fn=...)` に、コンテンツ層の表を渡す。
`characters/plan_options.py` が `Character.name` をキーに合法手を返す。
**新しいキャラを探索の対象にするときは、ここに1行足すこと。**
足し忘れると汎用ルールに落ちるので、例外は出ないまま不正な手が候補に入る。

原作で「条件が揃うと通常攻撃が強化通常に差し替わる」ものは、素の `basic` を
選択肢から外してある（セイバーの強化通常待ち、Mortenax Blade の結界中）。
正しさと、分岐が減って探索が軽くなることの両取り。

### 探索（`plan_search.py`）— 下界で枝を刈る

素朴なビームサーチは、**改善しないと確定した枝の評価に大半の時間を使う**。
順位情報を完全に保とうとするのが無駄で、欲しいのは最適解1本だけ。

**経過行動値は単調非減少である。** したがって台本 P について、

```
下界(P) = P.trace[len(P)].elapsed_av      決定点 len(P) が求められた時点の経過AV
```

は「P をどう延長しても、決着時の行動値がこれを下回らない」ことを意味する。
既に撃破AV B の台本を持っているとき、`下界(P) >= B` なら
**P の部分木は丸ごと切ってよい**。

この下界が使えるのは `Decision.elapsed_av` を記録しているため。
`ctx.current_time` は主ループが各ターンの頭で更新し、`elapsed` は増える一方なので、
決定点の時刻はそのまま決着AVの下界になる（`--verify` の項目5が毎回確かめる）。

**暫定解はタダで手に入る。** 各候補は「台本で固定した前半 ＋ キット既定で最後まで」を
1戦闘走らせて評価するが、これは**それ自体が完成した1本の台本**なので、
勝っていればその撃破AVをそのまま暫定解に使える。
空の台本（＝キット既定）の評価が終わった瞬間から下界が働く。

#### 並列評価とシナリオ（v25）

`search()` は `ProcessPoolExecutor` で子の評価を並列化する。`--workers` で数を指定。

敵HPは `--hp` で上書きできる（`plan_search.install_scenario`）。
**敵の形（速度・flat_damage・弱点・靭性）は `hsr_sim.build_enemies` が1箇所で持ち、
`install_scenario` はHPという軸だけを差し替える。**

```
ProcessPoolExecutor(initializer=_init_worker,
                    initargs=(SCENARIO_HP, SCORE_MODE, CLOSURE_LEAVES))
```

`initializer` を省いてはいけない。**spawn（Windows / macOS の既定）の子は
モジュールを import しなおすのでシナリオを失い、例外を出さないまま既定のHPで走る。**
fork（Linux の既定）では親の状態を引き継ぐので露見しない。
スコアも同じ理由で渡す（`install_score`）。

#### スコア（`--score`、v26）

節点の値の作り方を選ぶ。**既定 `av` は v25 と1ビットも変わらない**
（`install_snap_hook()` も掛からない）。

| 値 | 節点の値 | 閉包 |
|---|---|---|
| `av` | 「台本で固定した前半 ＋ キット既定」1戦闘の撃破AV | 張らない |
| `burst` | 上に加えて、0行動値の閉包の最良の葉の撃破AV（＝スコアB） | 全節点に張る |

B が効く経路は2つ。①順位付け（幅で切るときの並べ替え）と
②暫定解（葉の勝利AVで `incumbent` を縮める）。

**下界は一切変えていない。** B は上界を良くするだけなので、
`--width 0` の最適性の保証はそのまま成り立つ。

実装上の約束（破ると静かに壊れる）:

**前置は `SnapPlan.snap_script`。** 台本を使い切ってから起点に着くまでの間に
fallback が答えた決定点を含むので `script` より長い。`script` を前置にすると
葉が再生できない（v25 exp20 の失敗）。`search()` の末尾で最良の葉を
素の `Plan` で1回再生し、AVが食い違えば `AssertionError` で落とす。

**`burst` では「決定が親と同じ子」の再利用が使えない。** 起点は
`len(script)` で決まる（`SnapPlan.maybe_snapshot`）ので、台本が1手伸びると
起点が次のフレームへ移る。A は同じでも B は別物になる。
`stats.reused` が `burst` で常に0なのはこのため。

**閉包の打ち切りは葉数だけで行う**（`--closure-leaves`、`time_limit=INF`）。
時間で打ち切ると戦闘数が非決定的になり、設定どうしの比較が成立しない。

**単位を揃える。** 閉包の中で撃破に至った葉だけ `ctx.current_time` の生値で
返るので、`round(_, 1)` に落として `BattleResult.elapsed_av` と揃える。

**`BurstCache` はプロセスを跨げない。** ワーカごとの表になるので、
並列実行の戦闘数は逐次（`--workers 1`）と一致しない。**比較実験は逐次で行う。**

#### 幅で切ることの限界（v25 実験22）

**閉包を順位付けに使うと、必要な幅が減る。**

```
4.5M×3   目標 63.3（再生で裏取り済み）
  スコアB   最小幅 ( 64,  72]    幅 72 / 5239戦闘
  スコアE   最小幅 ( 88,  96]    幅 96 / 7224戦闘   （暫定解のみ）
  スコアA   最小幅 (192, 256]    幅256 / 8253戦闘   （閉包なし）
```

1節点あたり約3.5倍重いが、必要な幅が3.6分の1になるので**戦闘数で約4割得**。
ただし**秒では A が勝つ**（A 207秒 / B 316秒）。差は閉包の `deepcopy` と
指紋計算のぶんで、戦闘そのものではない。**判定には戦闘数を使うこと。**

⚠ **この表は `exp22_score_cost.py` のビームでの測定であり、`plan_search` の
費用ではない。** exp22 のビームは再利用も枝刈りも `plan_search` より弱い。
v26 の組み込み後に測ると、同じ 63.3 に **`plan_search` の A は 3818戦闘**で
到達した（exp22 の A は 8253戦闘）。**A と B の比をそのまま持ち込まないこと。**
v26 の実測は `../_archive/solver_docs/EXPERIMENTS_v26.md` 検証4。

シナリオ依存が強く、`4.5M×3高速` では A が勝つ。**B を無条件に使うのは正しくない。**

**過去の値と突き合わせるときは、v23 の不具合修正の前後どちらの世界かを必ず確かめる。**
v22 の「厳密解 74.0」はバグを踏んだ台本で、修正後に再生すると 126.6 になる。
修正後の 74.0（`log/best_search.txt`）とは別物で、**数字の一致は偶然**。

ただし正解の枝は深さ16 付近で**閉包が空になる**（資源を溜めている最中で、
0行動値でできることが無い）。この層では B は A に退化するので、
幅を減らせる度合いには上限がある。

詳細と、否定された路線の一覧は `../_archive/solver_docs/HANDOFF_v25_closure.md` §9。

親を処理する順序は下界の小さい順。同じ深さの中でも、先に暫定解が縮めば
後続の親をその場で切れる。

#### 観測フック（`install_observer`、v27）

各深さの終わりに呼ばれる**診断専用の覗き窓**。既定は `None` で、何もしない。

```python
ps.install_observer(fn)   # fn(depth, children, kept, dropped, pruned, incumbent)
ps.install_observer(None) # 外す
```

**探索の一部ではない。** 呼ばれるのは `frontier` が確定した後で、戻り値は使わない。
したがって観測子を付けても、得られる台本・戦闘数・枝刈り数・最適性の保証は
完全に同じになる（v27 で `av` と `burst` の両方について、探索出力の全文一致と
`best.script` / `stats` の一致を確認した。`../_archive/solver_docs/EXPERIMENTS_v27.md` 検証1）。

`pruned` と `dropped` を集めるのは観測子が付いているときだけなので、
**外していれば実行経路も v26 と変わらない**。

親プロセスでしか呼ばれない。子は `_init_worker` で初期化されるので `None` のまま。

読み手は `exp23_branch_dump.py`（§21-0。参照ステータスの修正は §15-4）。

**最適性の保証**

枝刈りは「改善しないと証明できた枝」しか切らない。したがって
**一度も幅で候補を捨てずに探索が閉じたなら、得られた台本は真の最小AV**である
（この構成・このシナリオ・この合法手の定義のもとで）。
`--width 0` で幅無制限にでき、`plan_search.py` は保証の有無を必ず出力する。

実測（**旧シナリオ** 敵HP300万、1戦闘 約0.4秒）

| 版 | 設定 | 戦闘数 | 時間 | 結果 | 保証 |
|---|---|---|---|---|---|
| 枝刈り無し | 幅10 | 167 | 68秒 | 41.4 | 無し |
| 枝刈り無し | 幅30 | 680 | 312秒 | 41.4 | 無し |
| **枝刈りあり** | **幅無制限** | **64** | **35秒** | **41.4** | **あり** |
| 枝刈りあり | 幅10 | 39 | 21秒 | 41.4 | 無し |

現行シナリオ（敵HP200万）では `--width 0` が **196戦闘 / 約5秒 / 深さ15** で閉じ、
41.4 AV に最適性の保証が付く（v22 の高速化で60秒から縮んだ。§13）。敵HPを下げたぶん決着が早くなり、
同じ深さに入る枝が増えたため戦闘数は旧シナリオより多い。

幅30の探索より**10分の1の戦闘数**で、しかも最適性が付く。
枝刈り無しの版が深さ26まで伸び続けていたのに対し、**深さ9で探索が閉じる**。
速い台本ほど決定点が少ない（戦闘が短い）ので、深い枝は本質的に見込みが無い。

**評価関数は `analysis.rank_key`**（§12）。撃破AVのペナルティ合成は v21 で廃止した。

```
勝利     (0, 撃破AV)          小さいほど良い
非勝利   (1, -削ったHP)       削った量が多いほど良い
```

**暫定解は2つの役割に分かれている。混ぜないこと。**

| 変数 | 何を持つか | 非勝利を入れるか |
|---|---|---|
| `best` | 最終的に返す最良の台本（`rank_key` で比較） | **入れる。** 誰も勝てないときに削り量が最良の台本を返すため |
| `incumbent` | 枝刈りの上界。勝利した台本の最小撃破AV | **入れない** |

`incumbent` に非勝利を入れてはいけないのは、**枝刈りに使える上界が
勝利からしか得られない**ため。ある枝が勝利へ延びる可能性が残っている限り、
勝利は非勝利に無条件で勝つのでAVでは切れない。
`enemy_hp_removed` は「最大化 × 単調非減少」なので途中の値が下界にしかならず、
上界が無い。**つまり勝利の暫定解が出るまでは枝刈りが一切効かない。**

現シナリオでは空の台本（キット既定）が勝つので、最初の1戦闘が終わった瞬間から
枝刈りが働く。段階4で敵HPを上げ、どの台本も勝てない領域に入った瞬間に
全探索へ落ちるので、そのときは戦闘数か深さの上限が要る。

**必ず `SimSettings(crit_mode=CRIT_EXPECTED)` を固定する。**
`CRIT_RANDOM` だと同じ台本でも結果がぶれ、比較が成立しない。
**パーティは毎回ファクトリで作り直す**（前回のHP・EP・スタックを引きずらないため）。

**この枝刈りが使える条件**

成立の条件は「AVだから」ではなく、**指標が進行に対して単調で、
その向きが最適化の向きと逆であること**。

| 指標の性質 | 最小化したい | 最大化したい |
|---|---|---|
| 累積量（単調非減少）— 経過AV、総ダメージ、必殺技回数、削ったHP | **枝刈り可**（現在値が下界） | 不可 |
| 極小値（単調非増加）— 味方の最低HP、最低SP | 不可 | **枝刈り可**（現在値が上界） |
| 非単調 — SP収支など | 不可 | 不可 |

撃破AVの最小化は前者の一例にすぎない。指標を変えるときはこの表で
可否を確かめること（§12）。

### 検証

`python3 plan_search.py --verify` が4項目を確認する。

1. `Plan` 無し と 空の台本が完全一致（台本機構が挙動を変えていない）
2. 既定方針が選んだ手をそのまま台本に書き起こしても完全一致
   （決定点の番号付けと選択肢の求め方が、実際の選択と食い違っていない）
3. 選べない手を書いた台本は例外になる
4. 各決定点の選択肢に、実際に選ばれた手が必ず含まれている
5. 決定点の時刻が単調非減少で、決着時の行動値を超えない（下界が下界として成立する）

`policies.py` への追加は既存の方針に触れないので、
`python3 regression.py baseline.pkl compare` は全ケース一致する。

### この段階でやらないこと

段階0は使い捨ての試作。結果の保存・再現の仕組み（台帳・サマリ）は段階1・2で作る。
敵HPを振った頑健性チェックは段階4に回してある。
台本はシナリオ専用なので、敵HPが数%変わるだけで最適な保留タイミングが
入れ替わりうる、という性質は残っている。

---

## 12. 指標層（`analysis/metrics.py`）

最終目的は「遺物・オーナメント・光円錐・パーティ・行動方針の最適化」なので、
**構成どうしを比べる物差し**が要る。指標層は1戦闘の結果を
「1構成=1行」の台帳に載るスカラーへ畳む。

### 目的関数と診断量を混ぜない

指標は2種類ある。要求されるものが違うので、一緒くたに並べると設計が決まらない。

| 役割 | 要件 | 枝刈りとの関係 |
|---|---|---|
| **目的関数** | 全順序が付くこと。単調性が枝刈りの可否を決める | ここだけが関係する |
| **診断量** | 人が読んで「なぜその順位になったか」が分かること | 一切関係しない |

**目的関数に使うのは3つだけ**（`outcome` / `elapsed_av` / `enemy_hp_removed`）。
残りは全て診断量で、方向も単調性も持たない。診断量に「最大化したい」と
書かないこと。撃破回数が多い台本が良いのではなく、速い台本がたまたま
撃破を多く含むだけで、因果が逆になる。

### 順位付け（`rank_key`）

```python
勝利     (0, 撃破AV)          小さいほど良い
非勝利   (1, -削ったHP)       削った量が多いほど良い
```

昇順で最小が最良。勝利は非勝利に無条件で勝ち、倒し切れなかった戦闘どうしは
「どれだけ勝利に近づいたか」で並べる。

**時間切れを経過AVで並べてはいけない。** `max_time` で頭打ちになるので、
その順序には意味が無い。かつては `10,000 + elapsed_av` のようなペナルティを
足していたが、台帳に `10041.4` という読めない値が並ぶうえ、
比較としても成立していなかった。

**総ダメージではなく削ったHPを使う。** `deal_damage` は
`target.hp = max(0, target.hp - amount)` でHPを止めるが、
**ログに記録するのは計算値そのもの**なので、残HPを超えた分（オーバーキル）が
混ざる。それで順位を付けると「最後の一撃が大きいだけの構成」が過大評価される。
`heal` が溢れた分を回復量に数えないのと同じ理由（`core/context.py` の註釈を見ること）。

### 耐久は目的関数にも制約にも入れない

全滅すればダメージ出力が止まり、勝利は構造的に不可能になる。
順位付けが勝利を非勝利より必ず上に置くので、**耐久は自動的に罰せられる**（§10）。

ただし**部分的な死は罰されない**。フォフォがAV30で倒れても
残り3人がAV45で撃破すれば、全員生存でAV50より上位になる。
「速いほうが良い」という目的に照らせば正しいので、仕様として残してある。

### 削ったHPだけはエンジンが直接持つ

`BattleResult.enemy_hp_total` / `enemy_hp_removed` は
`core/simulation.py` が計算する。**ログから復元できないため。**

- `format_enemy_state` が出すのは残HPだけで、**敵の最大HPはログのどの列にも無い**
  （味方の `ally_hp` は `名前[残り/最大]` と両方を持つが、敵は `hp=` のみ）
- `snapshot_state` が写すのは現ウェーブの敵だけなので、
  複数ウェーブでは倒し終えたウェーブが最終行から消える

基準は `max_hp` ではなく**開始時の `hp`**。初期状態で傷ついた敵を置いたときに、
与えていないダメージを数えないため。`Enemy` は全ウェーブぶんが戦闘の
最初から最後まで残るので、決着後の引き算だけで済む
（倒し終えたウェーブは `hp=0`、未着手のウェーブは無傷）。

**これが「復元できないから足す」の唯一の例外。** 他の指標は全て
`result.rows` から数える。エンジンに集計を足したくなったら、
まず本当に復元できないのかを確かめること。

### 集計元はメモリ上の `BattleResult`

保存したCSVを読み直さない。CSVは人が読むための整形済みの表であって、
指標の一次情報源にすると書式を変えた瞬間に例外も出さずに壊れる。

### 入れないもの

| 何を | なぜ | どこで見るか |
|---|---|---|
| キャラ別の分解（誰が何ダメージ出したか） | 列数が編成に依存し、編成を変えると台帳の列が揃わなくなる | `log_analyzer.py` |
| 時系列（AVに対する累積の推移） | 1行に収まらない | `log_analyzer.py` |

### 指標の一覧

| 群 | 列 | 内容 |
|---|---|---|
| 決着 | `outcome` `elapsed_av` `waves_cleared` `total_waves` `rows` | どう終わったか。`elapsed_av` は生値（ペナルティを混ぜない） |
| 進捗 | `enemy_hp_removed` `enemy_hp_total` `progress` | どこまで行ったか（`progress` は0〜1） |
| 火力 | `damage_dealt` `overkill` | `damage_dealt` はログ由来でオーバーキル込み。差が `overkill` |
| 行動 | `basic_count` `skill_count` `enhanced_basic_count` `ultimate_count` `follow_up_count` `break_count` `enemy_turn_count` | なぜ速い／遅いか |
| 資源 | `sp_min` `sp_end` | SP枯渇が律速か |
| 耐久 | `ally_min_hp_ratio` `deaths` `total_healing` | 崖からどれだけ離れていたか |

**`overkill` は捨てずに持つ。** 過剰火力にどれだけ払ったかの直接の指標で、
火力系サブステの投資が飽和した点を見つけるのに使う（段階6）。
実測ではキット既定で5.8%、最良台本で11.3%。速い台本ほど過剰火力を捨てている。

**通常ターン数（`turn_count`）は入れていない。** ログから正しく数えられないため。
`depth==0` の味方の行を数えると、Mortenax Blade の天賦による追加戦闘スキル
（`follow_up` かつ `depth==0`）やセイバーの即行動が混ざる。
数えたくなったらエンジン側に印が要る。**数えられない量を
それらしい名前で置かないこと。**

**`deaths` は `ally_hp` の `,ko` から数える。** `knock_out` はログ行を残さないので、
`knocked_out` という行動名を当てにできない（`log_analyzer.py` の
`SYSTEM_ACTIONS` に名前はあるが、エンジンは一度も出していない）。

### `_fill_log` の `snapshot_state()`（v21で追加）

`ally_hp` / `enemy_state` は `reserve_row` が席を取った時点＝**行動前**の値のままだった。
同じ行の `buffs_received` は行動後に取り直されるので、参照時刻が食い違っていた。
実害の一例: トリビーの必殺技の行で、バフ欄は発動後を指しているのに
最大HPが発動前の `3763.5`（正しくは `5130.3`）になっていた。

v21 で `_fill_log` に `snapshot_state()` を足して揃えた。指紋は8列だけを
見ているので回帰は全ケース一致のまま、詳細列が134行動いた。

**なお、この修正は `ally_min_hp_ratio` を1ケースも動かさなかった**（全11ケースで
前後一致）。最低HPを決めているのは常に敵ターンの行で、そこは
`_take_enemy_turn` が既に取り直していたため。刃のHP支払い
（`2782.7 → 2504.5`）も敵の攻撃が作る谷より浅い。
修正の値打ちは参照時刻の整合と、HPを大きく支払うキットが将来入ったときに
指標が静かに過大報告する罠を先に潰したことにある。

---

## 13. 速度の前提（v22 実測）

1戦闘 **417ms → 32ms（13倍）**。台本探索は 60秒 → 5秒。
**すべて純粋なリファクタで、全11ケースの指紋は一致している。**

掃引（段階2）は「1構成 = 1戦闘」ではなく「1構成 = 探索1回」になるので、
ここの速度がそのまま実験の回転数になる。100構成の探索つき掃引が
107分から13分になった。

### なぜ `stats.py` が実行時間の大半だったか

`Stats` は **45個の float を束ねた値オブジェクト**で、装備の6層もバフも
デバフも同じ器・同じ加算で重なる（§4）。つまり
「実効ステータスを知る」＝「加算する」であり、加算が最も熱い経路になる。

`effective_stats` は1戦闘で **1,216回** 呼ばれる。内訳（実測）:

```
  621  final_hp     ← 51%。刃のキットがHP参照で、ログの ally_hp も毎行通る
  164  final_spd    ← ターンループが毎tick全員の速度を求める
   83  compute_damage      83  crit_coefficient
   57  reduce_toughness    48  current_energy_regen
```

最適化前は1戦闘で **22,469回**の `Stats.__add__` が走っていた。

### 何を削ったか

| # | 何を | 効果 |
|---|---|---|
| ① | `__add__` / `__mul__` から `dataclasses.fields()` を排除し、位置引数で構築 | 417 → 212 ms |
| ② | `StatSources.total()` をキャッシュ（+ `StatSources` を凍結） | → 141 ms |
| ③ | `sum_buffs` で層数1の掛け算と先頭バフの加算を省く | → 68 ms |
| ④ | `final_*` が45個ではなく必要な3個だけを合成する | → 32 ms |

①は `fields()` を1戦闘32,043回呼んでいたのを消した。
②は装備6層の合計が戦闘中に変わらないのに毎回6回足し直していた（7,296回ぶん）。
④は `final_hp` が要るのが `base_hp` `hp_pct` `hp_flat` の3つだけなのに、
45個すべてを合成した `Stats` を確保していたのを直したもの。

残る加算は**バフの合計そのもの**で、`呼び出し回数 × バフ数` という本質的な量
（`sum_buffs` が見るバフ数は最頻7個、最大18個）。これ以上詰めるには
`effective_stats` のメモ化か `Stats` の疎な表現が要るが、
前者は無効化漏れが例外を出さずに古い値を返すので**採らない**。

### 破ってはいけない前提

`check_architecture.py` の「Stats の構築前提」が3つとも検査する。

**1. `Stats` に `init=False` のフィールドを足さない**
`__add__` は `self.__dict__` から値を引く。`init=False` のフィールドは
クラス属性になりインスタンスの `__dict__` に入らないので、最初の加算で
`KeyError` になる。落ちること自体は安全だが、例外が出るのは
`gear/substats.py` の読み込み中など**原因から遠い場所**なので、検査が名指しする。

**2. `StatSources` の凍結を外さない**
`total()` のキャッシュは「戦闘中に層が変わらない」ことに依存する。
凍結を外すと、層を差し替えたときにキャッシュが**黙って古い値を返す**。
差し替えは `swap()` が新しい実体を返すので、凍結していて困ることは無い。

**3. `Stats` のフィールドに代入しない**
`sum_buffs` は層数1のバフの `Stats` を**そのまま返す**（確保を省くため）。
書き換えるとバフの定義そのものが書き換わり、以後その効果が全キャラで変わる。
`Stats` は値オブジェクトとして扱い、変更は `with_()` で新しい実体を作ること。

**`Stats` 自体は凍結していない。** 凍結すると `__init__` が
`object.__setattr__` 経由になり、1戦闘22,000回の確保が効いて
32ms が 105ms まで戻る。代わりに上の検査3で守っている。

---

## 13-B. 変更履歴（v42 → v43）

### 13-B-0. `beam/fingerprint` を Score A とは別算法として追加した

現行 `scoreA` の評価・幅選抜・登録名は変更していない。新算法は
`fingerprint_beam.py` として分離し、`bench.py` へ `beam/fingerprint` の名で登録した。
共通なのは台本を1手ずつ伸ばす骨格、Score A の順位、AV下界だけである。

幅選抜は、従来どおり `(score, bound)` で境界を決める。境界より明確に良い枝は
全て残し、境界と完全同点の枝だけを**次の決定点の局面指紋ごとに巡回**する。
指紋が一致しても枝は合流・削除せず、各組から1本目、2本目……と取る順番だけを変える。
追加の戦闘や先読みは行わない（`COMBAT_THEORY` 原則7.7・7.9）。

v34 の指紋をそのまま流用していない。v42で増えた次の状態を含めた。

- ターン種別・所有者・位相（未来を変えない通し番号 `turn_id` は除外）
- 味方・敵・SP・現在AV・ウェーブ
- バフの残りターン・層・所有者とキャラ固有状態
- カウントダウン、保留中の追加攻撃、反応解決中か
- 被弾先・ランダム対象を変えうる乱数系列

指紋は各決定点で同じ添字に保存する。これにより、キット既定と同じ手を選んだ子を
再戦闘せず親から再利用しても、その子の**次の**決定点の指紋を取り出せる。
再帰走査は1局面内で既訪オブジェクトを共有し、所有者参照を兄弟フィールドから
繰り返し辿る指数的な走査を防いだ（最適化前2.3秒/戦闘、修正後0.12秒/戦闘）。

### 13-B-1. v42で境界同点群を取り直した

`exp29_boundary_scatter.py` は観測専用で、探索の選抜を変更しない。Score A・幅500を
自然終了まで走らせ、幅境界と同じ `(score, bound)` の枝だけを再生した。

```
境界のあった深さ             34
境界同点枝（深さ間の延べ）   10,571
完全指紋の重複分              5,533（52.3%）
完全指紋巡回で選抜が変わる   32深さ / 延べ851本
```

多軸均等化は34深さすべてで延べ1,044本を入れ替えたが、軸の選択と重みという新しい
恣意性が入るため未採用。まず過去に実績のある完全指紋だけを1軸として比較した。

4.5M×3・幅500・戦闘上限なし相当の再測定:

| 算法 | 最良 | 探索戦闘 | 深さ | 台本 |
|---|---:|---:|---:|---|
| `scoreA` | 126.7 AV | 17,968 | 46 | 基準 |
| `beam/fingerprint` | 126.7 AV | 17,928 | 46 | `scoreA` と同一 |

差は40戦闘（0.2%）だけで、**この1シナリオでは最終解の改善は無い**。
壁時計は `scoreA` 約181秒に対し `beam/fingerprint` 275秒で、指紋計算ぶん遅い。
正準の比較値は戦闘数だが、運用費用としてこの差は残す。別シナリオでの優劣は未測定。

`test_fingerprint_beam.py` は境界巡回・上位層の保存・Decisionと指紋の1対1対応を固定する。
`plan_search.search` は `evaluator` / `width_selector` の差し替え口を持つようになったが、
既定値は従来の `evaluate` / 上位切りであり、`scoreA` と `scoreB` は変わらない。

---

## 13-A. 変更履歴（v41 → v42）

### 13-A-0. ターン状態機械を実装した

- `TurnKind`・`TurnPhase`・`TurnState` を追加し、戦闘中の処理を必ずターンへ所属させた。
- 戦闘開始とウェーブ開始をシステムターン、召喚物の手番を味方ターンとして扱う。
- 味方は開始時減算→行動前必殺→本行動→反応→終了時減算、敵は行動前必殺を除いた順とした。
- 追加攻撃を即時実行からFIFOキューへ変え、反応位相で追加攻撃→必殺技を反復する。
- EP変化と `record_action` から必殺技の即時判定を外した。
- 敵の本行動も `begin_action` / `record_action` で閉じるようにした。
- ログへ `turn_id`・`turn_kind`・`turn_owner`・`turn_phase` を追加した。

過去の実験結果はこの変更前の状態遷移に基づくため、アルゴリズム比較には再利用しない。

---

## 14. 変更履歴（v40 → v41）

### 14-0. 行動順遅延の0下限を撤廃した

原作の行動順遅延は現在の行動点が少なくても指定割合をそのまま減算し、負値を許す。
v40までは `BattleContext.delay_action` が次のように0で下げ止めていた。

```python
# v40まで（誤り）
unit.action_point = max(0.0, unit.action_point - AP_THRESHOLD * pct)

# v41
unit.action_point -= AP_THRESHOLD * pct
```

例えば AP=1000 に25%遅延を与えた結果は0ではなく−1500である。速度100なら
次の手番までの時間は100 AVではなく115 AVになる。追加の15%遅延も−3000まで
累積し、負値であることを理由に失われない。

弱点撃破の25%遅延と Mortenax Blade E1のカウントダウン15%遅延は、どちらも
この共通APIを使う。`core/simulation.py` の
`max(0, (AP_THRESHOLD - action_point) / speed)` は、既に閾値へ達した主体に
負の待ち時間を返さないための処理であり、APの下限制限ではないので変更しない。

### 14-1. 理論と無戦闘モデルも同じ定義へ揃えた

`COMBAT_THEORY.md` の行動点の定義を $p_u \leq \Theta$ とし、遅延を
$p_u \leftarrow p_u - \Theta\pi$ に訂正した。即行動による $p_u=\Theta$ は
手番消費までの過渡状態で、遅延側には下限がない。

`budget_search.py` が観測関数を利用する `exp24_av_lattice.py` にも同じ0下限の
写経があったため、独立モデルだけが旧挙動を列挙しないよう同時に修正した。

### 14-2. 修正前後の戦闘差

v40基準との比較では11件中9件が完全一致した。勝敗種別と決着AVは全11件で不変。
差が出たのは遅延が実際に時刻へ効く長期戦2件だけだった。

| ケース | v40 | v41 |
|---|---|---|
| 長期戦 | 463.7 AVの敵行動が最初の差分 | 472.2 AVの敵行動が最初の差分 |
| 刃・長期戦 | カウントダウン満了339.7 AV、全166行 | 満了347.3 AV、全165行 |

両ケースとも最終結果は `timeout` のまま、それぞれ867.5 AVと898.7 AVである。
`test_action_order.py` は負値、累積、次手番115 AV、弱点撃破、カウントダウンの
5経路を固定する。

### 14-3. 探索性能についてのv40の解釈を訂正した

v40で63.3へ届かなくなったことや完全探索が長くなったことを「算法の性能退行」と
表現したが、これは比較として成立しない。バフの重複を除いたことでパーティ出力と
探索問題そのものが変わったのであり、算法性能の低下を示す測定ではない。

その後、同じ修正後パーティを `scoreA` で6,000戦闘探索し、観測最良を
147.6から **126.7 AV**へ更新した（12ワーカーで51.7秒）。完全51判断の再生でも
126.7 AVを確認済みで、今回の遅延修正後も同じ結果を再現した。
`Scenario.best_known_av` は表示台帳だけ126.7へ更新し、算法の予算・枝刈り・順位には
使わない。

指定検査の `budget_search.py --width 88 --key fingerprint` は、構造予算
63.2911 AVには未到達、探索中の最良147.6 AV / 1,769戦闘（114.7秒）で正常終了した。
これは63.2911への固定予算探索の観測値であり、別算法 `scoreA` の全体観測最良
126.7を上書きするものではない。

---

## 15. 変更履歴（v39 → v40）

### 14-0. 同じ状態の再付与を重複加算から更新へ直した

原作で同じアイコン・同じ状態として再付与される次の効果が、実装では
`apply_buff` により別個の `Buff` として加算されていた。`refresh_buff` を使い、
既存効果の残りターンと値を更新するよう修正した。各数値は同じ効果を2回発動した
直後の実測である。

| 効果 | v39 | v40 |
|---|---:|---:|
| セイバー天賦・与ダメージ | 2個、合計132% | 1個、66% |
| セイバー秘技・攻撃力 | 2個、合計70% | 1個、35% |
| フォフォ必殺技・攻撃力 | 2個、合計128% | 1個、64% |
| 報われぬ戴冠、最大EP 299 | 2個、合計80% | 1個、40% |
| 報われぬ戴冠、最大EP 300以上 | 4個、合計160% | 1個、80% |

光円錐の最大EP 300以上の追加40%は別状態ではなく、同じ
`Coronation_ult` の値を80%にする。境界の299/300も
`test_content_buffs.py` で固定した。

### 14-1. 修正前後の戦闘差

旧 `baseline.pkl` と比較すると、11ケース中10ケースの指紋が変わり、
「倒れた味方」だけが完全一致した。勝利・敗北・時間切れの種別が入れ替わる行は
0件だったが、決着時刻または行数は次の2件で変わった。

| ケース | v39 | v40 |
|---|---|---|
| 基本 | victory 165.4 AV / 17行 | victory 293.0 AV / 29行 |
| 耐久 | victory 151.6 AV / 22行 | victory 151.6 AV / 27行 |

残る8件は最終結果・AV・行数が同じで、途中ダメージまたは追加行動の指紋だけが
変わった。平均値ではなく、各ケースの最初の差分行と最終結果を個別に確認した。

探索への影響は大きい。`4.5M×3` の同じ幅88・同じ構造予算
`10000/158` では、v39 の **63.3 AV / 1,567戦闘**に対し、v40 は
**63.3へ未到達、観測最良147.6 AV / 1,769戦闘**となった。
`solve/bisect2` の3,000戦闘でも観測最良は147.6 AV（2,906戦闘）だった。
これは旧63.3が重複バフを火力として使っていたことを示す差であり、既知最良の
147.6は表示台帳にだけ記録する。算法の探索予算は敵初回手番の構造値から変えない。
補助の `plan_search.py --width 0` はv39の約5秒という記録を再現せず、5分で停止した。
必須の `--verify` は通過した。当時は性能退行と解釈したが、v41で撤回した。

### 14-2. フィルター自己検査を探索予算から分離した

旧基準台本は修正後の63.2911 AVでは勝てないため、同じ予算で前置を検査すると
フィルターの誤りではなく「基準台本が予算超過」で検査が中断した。
`budget_search.verify` は既知の到達時刻を使わず、仕様上の地平
`ps.MAX_TIME`（300 AV）で許容性だけを検査する。実際の探索は引き続き
`args.budget` を使うため、147.6をパラメータ経由で算法へ渡していない。

### 14-3. この版で触っていないもの

フォフォの状態保持者と減算時点、セイバーおよび光円錐を含む各効果の減算時点は
この版では変更していない。非重複という1軸だけを修正し、原作との残差は個別の
コンテンツ仕様書に残した。

---

## 16. 変更履歴（v38 → v39）

### 14-0. Experiment と Handoff を作業リポジトリから分離

`docs/` に残っていた Experiment 10件と Handoff 8件は、実行コードから読み込まれず、
現在の作業資料としても使わないことを確認した。削除はせず、まとめて
`../_archive/solver_docs/` へ移動した。

これまで「現在の引き継ぎ」「着手前必読」とされていた文書も含め、全18件を
過去資料として扱う。現行文書とコードコメントから参照する場合は、アーカイブ先を
明示する。この版では戦闘コードの挙動を変更していない。

---

## 17. 変更履歴（v37 → v38）

### 14-0. 過去のアーキテクチャ文書を作業リポジトリから分離

`docs/` 直下に v13〜v37 の固定スナップショットが並び、現行文書を見つけにくく
なっていた。過去版は削除せず `../_archive/architecture_docs/` へ移動した。

作業リポジトリには次の2ファイルだけを置く。

| ファイル | 役割 |
|---|---|
| `docs/ARCHITECTURE.md` | 常に更新する現行の正本 |
| `docs/ARCHITECTURE_v38.md` | v38 の固定スナップショット |

古い引き継ぎ文書に残っていた ZIP 出力手順は、当時の受け渡し方法を記録した
**旧運用**であることを明記した。この版では戦闘コードの挙動を変更していない。

---

## 18. 変更履歴（v36 → v37）

### 14-0. コンテンツ仕様を種類別・1コンテンツ1ファイルへ分離

キャラクター固有仕様だけでなく、今後大量に追加する光円錐・トンネル遺物・
次元界オーナメントも `docs/content/` 配下へ分けた。骨格の規約は本書、
個別数値と状態仕様は各コンテンツ文書を正本とする。

| 場所 | 内容 |
|---|---|
| `docs/content/README.md` | コンテンツIDと個別仕様書の索引 |
| `docs/content/SPEC_TEMPLATE.md` | 共通の状態表と実装差異の記載様式 |
| `docs/content/characters/` | セイバー、フォフォ、トリビー、モーディス・刃 |
| `docs/content/light_cones/` | 現在登録されている光円錐を1個1ファイルに分離 |
| `docs/content/relics/` | トンネル遺物を1セット1ファイルに分離 |
| `docs/content/ornaments/` | 次元界オーナメントを1セット1ファイルに分離 |

### 14-1. バフ仕様の最小表現を規約化

原作上の同一状態は1つの `Buff` とし、再発動は原則更新、独立層が明記された時だけ
複数保持する。状態表は「保持者」と「減算時点」を持つため、冗長な「最初の減算」は
導入しない。最初に減るイベントは付与イベントと通常のイベント順から導出する。

### 14-2. 監査で見つかった差異を仕様と分離

セイバーの与ダメージ、フォフォの攻撃力、褒賞なき戴冠の攻撃力について、
現在の `apply_buff` が再付与を加算してしまう差異を記録した。さらに、決意の減算主体、
学者4セットの実行不能、船長・サルソット・バナダイスの未実装部分、
グラモスの誤った速度 +6%実装を個別仕様へ記録した。

この版では**戦闘コードの挙動を変更していない**。既知差異の修正は、各仕様を基準に
個別の変更として行う。

---

## 19. 変更履歴（v35 → v36）

### 14-0. 予算 T が「答えの転記」だった（**神託の除去**）

台帳は `Scenario.best_known_av`（0.1 に丸めた**測定結果**）をそのまま予算 T に
使っていた。結果をパラメータとして使い回したことになり、
`ALGORITHM_INTERFACE` §5-1 が禁じる「既知の最適解の参照」を T という裏口から
行っていた。構成を振るスイープには既知最良が無いので、そのままでは使えない。

しかも精度が落ちて**探索が静かに壊れていた**。時間フィルターは生の値で比べるので

```
probe["elapsed"] = 63.29113924...  >  63.2911 + 1e-6   → 刈られる
```

となり、**敵の初回手番そのもの**（定理6.8 の特異点。63.29 に決定点が10個ある）が
丸ごと消える。既知の最適解はその瞬間に撃つので、解が構造的に到達不能だった。

```
切り詰め T = 63.2911     950戦闘で木が枯れて 76.6 止まり
厳密 T = 10000/158     1,693戦闘で 63.3 に到達（v34 の記録と一致）
```

**丸めの罠は4度目**（順位付け・比較・受理・**時間フィルター**）。受理は
`round(budget,1)` で丸め同士、刈りは生同士と、比較はそれぞれ内部では一貫していた。
**壊れていたのは T 自身**なので、フィルターを緩める必要は無い（緩めれば遅くなる）。

記録値 R から作れる最小の安全な T は**丸め区間の上端** `R + 0.05`。
**区間内の格子点に寄せてはいけない** — 一度そう書いて `1.2M×2×2波` を壊した
（区間内にフォフォの初回手番 41.381593 があるので寄せたところ、真の決着時刻は
それより後ろで既知解が排除され、到達 41.4/510戦闘 が 不到達 84.0/136戦闘 に落ちた）。
**格子点があることは、決着時刻がそこにある証拠ではない。**

### 14-1. 目的関数を辞書式に統一した

`max_time` を**一律 300** にした（原作で 300 が一区切り）。すると
「300 内には勝てない」シナリオが生まれ、決着AVだけでは行が丸ごと死ぬ。

```
(地平300AVでの残HP, 決着AV)     どちらも小さいほど良い

残HP = 0  → 倒せた。決着AVで比べる
残HP > 0  → 倒せない。残HPの小ささ＝出せたダメージで比べる
```

**必要な機構は既にあった。** `remaining_hp_at` が「予算終端の残HP、超過ダメージを
数えない」で、これがダメージ最大化そのもの。**保留が減点されない**のが要点
（63.3 の解は7回保留してから2回撃つ）。

### 14-2. 算法を4つ足した

| 名前 | 中身 |
|---|---|
| `budget/iterative` | 反復幅拡大。**幅を事前に決めない** |
| `chokudai/*` | 深さごとのキューに残す。`depth_window` でビームとの間を連続に |
| `solve/*` | **T を自分で決める求解器**。判定器を繰り返し呼ぶ |

**素の chokudai は最難シナリオに到達できない。** 枝刈りは `search` と同一なので
差は刈り方ではない。本数も足りている（`per_depth=1` で深さ24 を約101回伸ばせ、
ビームの88本を上回る）。違うのは**前線の凝集度** — ビームが深さ24 で触る88本は
「深さ23 で残した88本の子」＝連結した一本の前線だが、chokudai の101本は多数の親から
散らばる。順位が浅い層で盲目（定理6.1）な以上、散らばりは無作為抽出になる。

```
ビーム      凝集度 最大 / 可逆性 なし
chokudai    凝集度 なし / 可逆性 最大
```

**両者は同じ軸の両端**で、`depth_window` がその軸を連続にする。窓4層で
**63.3 / 1,394戦闘**（v34 の 1,693戦闘を更新）。

### 14-3. 求解器は神託なしで最適に届く

キット既定を1戦闘走らせて種にし（`ARCHITECTURE` §11「暫定解はタダで手に入る」）、
下界を最初の味方の手番から実測し、T を締めていく。

```
4.5M×3    solve/bisect2   63.3   （既知の最適）
12M単体   solve/bisect2   167.6  （既知の最適）
```

**`bisect2`（挟み込み＋判定1回の予算に上限）だけが両方で到達した。**
失敗判定は木を尽くすまで終わらず費用が予測できないので、上限が無いと
1回の不運な探りで全予算を失う。

### 14-4. 記憶化

`evaluate(script)` は台本だけで決まる純関数（不変条件8）。反復幅拡大は
`spread` が幅に単調なので広い段が狭い段をほぼ丸ごと含み、
**4,690回の評価のうち2,031回（43%）が重複**していた（同じ前置が最大5回）。

```
記憶化前  4,690戦闘 / 252秒
記憶化後  2,659戦闘 / 161秒
```

**否定リスト #2（状態の合流）とは別物。** 同一の前置を2度計算しないだけで、
探索の意味論を変えない。**編成・装備を振ったら `invalidate_eval_cache()` を呼ぶこと。**

### 14-5. 時間打ち切り

`max_seconds` を `budget_search.search` / `chokudai` / `plan_search.search` に。
**既定は無効** — 有効にすると同じ入力でも機械の速さと負荷で結果が変わり、
不変条件8「回帰は決定的」が成り立たない。比較の指標は戦闘数のまま（v26 の作法）。

門は `budget_search` が戦闘の直前（超過は1戦闘ぶん）、`plan_search` が層の頭
（並列評価が層単位なので途中で切れない。`scoreB` が20秒指定で90秒かかった）。

### 14-6. 追加・変更したもの

| ファイル | 変更 |
|---|---|
| `bench.py` | `Outcome.remaining_hp` / `rank_key` / `Scenario.budget_t` / `BattleBudget.seconds` / 算法4種 |
| `budget_search.py` | `chokudai` / 記憶化 / `Stats.best_final` / `max_seconds` |
| `plan_search.py` | `max_seconds` / `SearchStats.stopped_by` |
| `../_archive/solver_docs/HANDOFF_v36_solver.md`（当時の新規文書） | 引き継ぎ |

`core/` `characters/` `gear/` には触れていない。回帰11件・`check_architecture` 12項目・
`plan_search --verify` 5項目・`budget_search --verify` は通過。
`budget_search --width 88 --key fingerprint` が 63.3 / 戦闘1,567 を再現。

### 14-7. 踏んだ罠（記録）

- **丸めの罠4度目**（時間フィルター）。§14-0
- **記録値を格子点に寄せて既知解を排除した**。§14-0
- **窓と `per_depth` を同時に振って交絡させた**（§8「2つを同時に変えない」違反）。
  「窓4層が最適」は窓のおかげか本数のおかげか**切り分けられていない**
- **計測スクリプトに `if __name__ == "__main__":` を付け忘れ**、spawn の子が
  測定ごと再実行して増殖した。`plan_search.search` は `workers=1` でも
  `ProcessPoolExecutor` を立てる（plan_search.py:533）
- **`attempt_fraction` を「残り予算の割合」にしたら**判定の予算が
  `2000→1000→500…` と縮み、打切が8〜14回続いて予算を舐め尽くした。
  無駄を減らすつもりが形を変えただけだった

---

## 20. 変更履歴（v34 → v35）

### 14-0. 算法を統一的に評価する器を作った（`bench.py`）

**v25 以降の判定は「4.5M×3 で 63.3 に到達するか」の1本だけだった。**
しかも比べてきたのは常に2つ。遡ればスコアA・B・C・D と budget の4種があるのに、
**同じ土俵が無かった**ので「良くなった」の根拠が1シナリオ1比較のままだった。

器が決めるのは**入口と出口だけ**で、算法の中身には踏み込まない。
書き方は `docs/ALGORITHM_INTERFACE.md`。

```
run(scenario, budget, params) -> Outcome(best_av, battles, script, meta)

規約1  戦闘は必ず budget を通す（自前で回すと戦闘数が数えられない）
規約2  上限に達したらその時点の最良を返して打ち切る
規約3  best_av は再生して確認できる値。下界や推定値を返さない
```

共通の指標は**戦闘回数を固定したときの最良の決着AV**。
「既知最良に到達するまでの戦闘数」だとシナリオごとに正解が要るが、
順序を逆にすれば**正解を知らないシナリオでも測れる**。
編成を振ったときそのまま使えるので、装備探索の土台にもなる。

登録は器を書き換えずに行える（`bench.register`）。
**否定された算法も行を残す。** 再提案を防ぐ記録になる。

### 14-1. シナリオを仕様データで持つ（ウェーブ対応）

ウェーブはエンジン側に元からある（`core/simulation.normalize_waves`）。
無かったのは**与え方**だけで、`install_scenario` が単一HPしか受けなかった。

```
install_scenario(4_500_000)                  既定の形でHPだけ
install_scenario(30_000_000, count=1)        1体ボス
install_scenario(spec=((1_200_000,)*2,)*2)   ウェーブ
```

**仕様が持つのはHPとウェーブの形だけ。** 速度・靭性・弱点・`flat_damage` は
`hsr_sim` が1箇所で持つ。二重に持つと片方だけ直したときに黙って食い違う
（`SCENARIO_HP` の註釈と同じ理由）。

**HPは天下り式に置く。** v34 の途中で「キット既定が倒せるHP」から逆算していたが、
それでは編成を変えるたびに台帳が動き、比較の土台にならない。

### 14-2. キット既定が決着するかは条件ではない（**v34 の判断ミスの訂正**）

v34 で `30M単体` を「キット既定が `MAX_TIME` に当たる」ことを理由に
台帳から外したが、**誤りだった**。

- 順位（残HP）は予算窓の中だけを読むので、尾が時間切れでも計算できる
- 受理は台本自身が勝ったときに成立するので、既定の尾は関係ない

要るのは `max_time` が測りたい予算より大きいことだけ。
実測でも `30M単体` はキット既定 755.4 に対し scoreB が 602.0 を出しており、
**既定が届かない領域こそ算法の価値が出る場所**である。
`max_time` はシナリオの属性にした。

### 14-3. 追加・変更したもの

| ファイル | 変更 |
|---|---|
| `bench.py`（新規） | 器。`Outcome` / `BattleBudget` / `Scenario` / 登録簿 / 表 |
| `docs/ALGORITHM_INTERFACE.md`（新規） | 算法の書き方の指針 |
| `plan_search.py` | `install_scenario(hp, count, spec, max_time)`。`_init_worker` も対応 |
| `budget_search.py` | `Board(hp, count, spec, max_time)` |

`core/` `characters/` には触っていない。回帰11件・`check_architecture` 12項目・
`plan_search --verify` 5項目・`budget_search --verify` は通過。
`budget_search --width 88 --key fingerprint` が 63.3 / 戦闘1,567 を再現。

### 14-4. 踏んだ罠（記録）

`install_scenario` に軸（`count`）を足したとき、**子プロセスへ渡す
`_init_worker` を直し忘れた**。その関数の註釈に「子には伝わらないので
`_init_worker` から渡すこと」と書いてあったのに、である。
プロセスプールが落ちて気づいた。**渡す軸を増やしたら必ずここも直す。**

---

## 21. 変更履歴（v33 → v34）

### 14-0. 予算固定の探索が 63.3 に到達した

```
幅88   戦闘1,567   63.3 AV / 24手     ← Score B（幅96・6,552戦闘）の 4.2分の1
幅96   戦闘1,693   63.3 AV / 24手
```

`HANDOFF_v33` §9 の合格条件（幅96以下で到達、戦闘数が 6,552 未満）を満たした。
得られた台本は既知の25手とは**別解**で、素の `Plan` で再生して確認済み。

到達には独立した2つの修正が要った。

| 修正 | 場所 | 理由 |
|---|---|---|
| 受理判定を `round(budget, 1)` で行う | `budget_search.search` | 下記 14-1 |
| 枝を散らす組を **EP階級 → 決定点の局面の指紋** | `budget_search.group_key` | 下記 14-2 |

対照（同じ幅96、受理の修正は両方に入れた状態）:

```
EP階級    見つからず  戦闘1,741
局面指紋  到達 63.3   戦闘1,693
```

### 14-1. 受理判定が丸めを揃えていなかった（**不具合**）

`BattleResult.elapsed_av` は `core/simulation.py:187` で**小数1桁に丸められる**。
一方 v33 の受理は生の予算と比べていた。`63.3 > 63.2911` なので、

**既知の最適解をそのまま並べても「見つからず」と答える状態だった。**

幅160 の実行が `最良 victory 63.3` を持ちながら不到達を報告していたのが兆候。

**丸めの罠はこれで3度目**（v33 で順位付けと比較、v34 で受理）。
`elapsed_av` を予算と比べる箇所は、書くたびに丸めを確認すること。

### 14-2. EP階級は粗すぎた。**組だけが決定点を読んでいる**

v33 は「深さ9で最適解が落ちるのは、浅い層に区別する材料が無いから」と
書いたが、**これは誤りだった**。材料はあった。見ていなかっただけである。

深さ9の同じ組の24枝を、局面を再帰的に畳んだ指紋で見ると**14通りに割れ、
既知の最適解は単独の局面に立つ**。順位1との差:

| | 順位1 | 最適解 |
|---|---|---|
| 敵の残HP | 3.06M / 2.49M / 2.50M | 4.05M / 4.10M / 3.85M |
| Saber 炉心 | 4層 | 1層 |
| 刃のチャージ | 5 | 3 |
| 厄払い（速度）残続 | 3 | 4 |

これだけ違う局面が、予算終端の残HPでは同じ 7,758,208 になる。
**評価が「前置 ＋ キット既定で最後まで」1戦闘だから**で、
キット既定の尾が前置の違いを均している。§11 の病理の、より正確な形。

したがって:

- **予算終端の残HP（順位）は尾を読んでいる。前置の違いを見ていない**
- **組だけが決定点を読んでいる。** ここを粗くすると分解能が丸ごと失われる

組の数は深さ9で **13組 → 77組**。指紋は `ProbePlan` の採取点で
一緒に控えるので、**追加の戦闘は要らない**。

**指紋は手でフィールドを並べない。** 局面を再帰的に辿り、静的なもの
（キット・装備・ステータスの層・方針）だけ外し、循環参照は名前に潰す。
手で並べたときは `buffs[].duration` や `countdowns[0].owner.energy` を落とした。

**同一視には使わない。** 1つも捨てず、順番を変えるだけ（原則7.9）。

### 14-3. バフ充足度のペナルティは効かない（否定リスト #13）

`HANDOFF_v33` の本題だったが、順位が**1つも動かなかった**。
第2キー・第1キー・単独のいずれでも、最適解が残る最小の幅は128で同一。
理由は `../_archive/solver_docs/EXPERIMENTS_v34.md` 検証3 と否定リスト #13。

**否定の理由を取り違えないこと。** 「バフを測る量が無効」なのではなく、
**測る場所が「前置＋キット既定」のログだった**のが原因である。
同じ着想を決定点の局面から読んだのが 14-2 で、そちらは効いた。

### 14-4. `exp23` の因子分解が全キャラを攻撃力で割っていた（**不具合**）

参照ステータスはキャラごとに違う（`COMBAT_THEORY.md` 5.2）。
HP参照の3人は倍率の残差に「最大HP ÷ 攻撃力」を吸い込み、
**2.4〜3.5倍 過大**になっていた。

`exp23.reference_stat_map` を追加。**手で表を書かず**、キットの行動関数の
`__module__` からキットを引き当て、その `scaling_stat` の戻り値を
各ステータスと突き合わせて列名を決める。キャラを増やしたとき、
表ではなく実装が答える。

修正後は残差倍率がキットの定数と厳密に一致する
（`MULT_BASIC = 0.50`、`MULT_ULT = 0.30`、`0.72 + 0.24×2` など）。

### 14-5. 追加・変更したもの

| ファイル | 変更 |
|---|---|
| `budget_search.py` | `state_fingerprint` / `group_key` を追加。受理判定の丸めを修正。`--key {fingerprint,ep}`（既定 `fingerprint`） |
| `exp23_branch_dump.py` | `reference_stat_map` を追加。`collect_hits(rows, ref_map)` |
| `exp27_buff_penalty.py` | 新規。ペナルティの順位測定（否定的な結果） |
| `exp28_state_key.py` | 新規。組の作り方3通りの比較 |
| `../_archive/solver_docs/EXPERIMENTS_v34.md` | 当時の新規文書 |

回帰11件・`check_architecture` 12項目・`plan_search --verify` 5項目・
`budget_search --verify`・幅0 の健全性、すべて通過。

---

## 22. 変更履歴（v32 → v33）

### 14-0. `budget_search.py` の順位付けを直した（**まだ 63.3 に未到達**）

| 修正 | 理由 |
|---|---|
| 順位を「予算内ダメージ」→「**予算終端の残HP**」 | 超過ダメージを数えていた。保留が減点されて最適解が沈む |
| 比較を `round(budget, 1)` で行う | **ログの `elapsed_av` は小数1桁に丸められている**（`core/context.py:184`）。63.2911 の決着は `63.3` と記録され、生の値と比べると**決着が丸ごと除外**される |
| 幅の切り方を「上位から」→「**組を巡回して取る**」 | 残HPだけでは深さ12で185個の子が**7段階**に潰れ、同点内が台本の辞書順で決まっていた |
| 散らす軸に **EPの階級**（上に細かく下に粗く） | EPは線形に効かない。効くのは「いま撃てるか」の一点 |

**EPの階級化は同一視には使わない。** 否定リスト #8（同時刻＝等価とみなす縮約、
一致率10%で否定）と同じ失敗を招く。1つも捨てず、順番を変えるだけにしてある。

### 14-1. 決着は1瞬間に集中している

既知の最適解は AV 63.2911 の**1瞬間に決定点が10個**並ぶ（台本25手の後半4割）。
`ultimate_order` で7回保留してから2回撃つ。追加攻撃は自動発火なので
決定点にならないが、必殺の可否は探索器から見えている。

**セイバーは AV 41.38 で既にEP満タン**で、63.29 まで保持している。
条件は「残り時間でEPを稼げるか」ではなく**「満タンにして保持できるか」**。
v32 の資源フィルターはここを読み違えていたので一度も発火しなかった。

### 14-2. 未達の原因（**深さ9で最適解が落ちる**）

```
最適前置の組 ((3,0,0,0), 0)  組の人数16  組内順位14位
組の総数 17  幅96 ÷ 17組 ≒ 各組6つ → 届かない
```

深さ12以降で 29〜50 組に分かれるのは**既に溜め切った後だから**で、
**溜め始める前の浅い層では区別する材料が無い**。§11 の病理そのもの。

→ **Score B の閉包（先読み）が要る**と見ている。未実装。

---

## 23. 変更履歴（v31 → v32）

### 14-0. `budget_search.py`（新規）

目的を「撃破AVの最小化」から**「予算 T での実行可能性」**に変えた探索。
`plan_search.py` は触っていない（63.3 に到達できる現行を壊さないため）。

残り時間 `Δt = T − t` が常に分かるので、O(1) の上限見積もりで
掘る前に刈れる。A* の許容的ヒューリスティック `h(n)` と同じ立場。

| フィルター | 許容性の根拠 |
|---|---|
| `time` | 経過AVは単調非減少。**無条件に許容的** |
| `resource` | 「T に勝つには 鷹×h・ダンス×d」という**仮説つき**。勝ち方がこの形だけとは証明していない |

順位付けは**予算内ダメージ**。Score A（進行の速さ）が 63.3 の解を
98パーセンタイルに沈める問題（§11）を、予算の終端で評価することで避ける。

`ProbePlan` は台本を使い切った決定点で必要なスカラーだけを控える
（`SnapPlan` の `deepcopy` は要らない）。

### 14-1. `h` を書くときの落とし穴（実測で全部踏んだ）

- **E6 を引くこと。** `必要EP = 最大EP × 回数` と書くと過大になり、
  **4 EP の差で既知の最適解を切った**。初回と以降3回ごとに 300 返る
- **現在のAPを観測すること。** AP=0 から数えて `ceil` すると、
  残りがわずかでも全員に1手番を与え、フィルターが一度も発火しなくなる
- **1回の必殺で乗る前倒しは高々 4900。** 1手番 10000 を作るには3回以上要る。
  「必殺回数ぶんだけ手番が増える」と書くと上限が数倍に膨れる
- **EPの配布元はフォフォの必殺だけ。** 全味方の必殺回数に掛けない
  （v29・v31・v32 で**3度**同じ誤りをした）
- 経過時刻の属性名は `ctx.current_time`（`elapsed` は存在しない）

**上限は「緩ければ安全」ではない。緩すぎると何も刈れず、厳しすぎると最適解を切る。**

### 14-2. 許容性の機械検査（`--verify`）

`log/best_search_633.txt` の全前置に対して `h` が一度も False を返さないこと。
**内訳（現在EP・未来の上限・必要EP）を出すこと。項目の欠落は合計を見ても分からない。**

### 14-3. 未了

- 63.3 に未到達（幅48・深さ26 で 76.6）。幅か順位付けかの切り分け
- 資源フィルターがこのシナリオで一度も発火しない（拘束しているのは時間）

---

## 24. 変更履歴（v30 → v31）

### 14-0. 速度を自由変数にすると爆発する（実験26、**否定的な結果**）

`exp26_av_intervals.py`（新規）。速度状態を区間ごとの自由変数にして
「落とさない列挙」を試みた。落としてはいないが**規模が成立しない**。

| 地平 | 実験25（速度固定） | 実験26（区間ごと自由） |
|---|---|---|
| 70 AV | 215点 | 15,128点 |
| 120 AV | ― | 832,504点 |
| 240 AV | 8,678点 | メモリ不足 |

**理由: 通約可能性の喪失。** 速度が1つなら時刻は `100/速度` の格子に乗るので
違う経路が同じ点に落ちる。2つ混ざると `a/spd_on + b/spd_off` になり
**通約不能なので全部が別の点**。積がそのまま点の数になる。

### 14-1. 前倒し量の厳密な上限（後続でも使える）

`A >= 10000` は飽和して結果が同じ（`min(10000, ap+A)`）なので、
**`A < 10000` だけを見ればよい**。候補が 49通り → 15通り。近似ではなく厳密。

### 14-2. 厄払いが切れる時刻

`Huohuo_exorcism_spd` は `owner=フォフォ` なので、**残続が減るのは
フォフォが手番を取ったときだけ**（`core/entities.py:85`）。
必殺技と追加攻撃は行動値を消費しないので減らさない。

```
開始 残2（A2、from_talent=False なので E1 の +1 が付かない）
更新 残4（スキル / 必殺技、EXORCISM_TURNS=3 + E1=1）

更新しなければ フォフォの手番2 = AV 110.35 で切れる
更新すれば     フォフォの手番4回ぶん ≒ 276 AV
```

v30 §14-2 の限界（240AVで 28/35）の原因はこれ。

### 14-3. 次の構造（未実装）

**区間分割。** 切り替えはフォフォの手番終わりだけで、300 AV では高々2〜3回。
区間内は速度が定数なので通約可能性が戻り、実験25 の族がそのまま使える。

```
到達時刻 = 区間の切れ目の列 × 各区間内は実験25 の族
```

生成経路の速度条件は探索器が検算できる累積回数で書く:
**「フォフォが厄払いを付与してから、フォフォの手番が N 回未満」**。

**否定済み**: 「フォフォの予定を先に列挙する」案は、フォフォ自身の手番時刻も
前倒しに依存するため同じ構造で爆発する。問題を1段ずらすだけ。

---

## 25. 変更履歴（v29 → v30）

### 14-0. 到達時刻と生成経路の辞書（実験25）

`exp25_av_points.py`（新規）。実験24 の状態空間探索を**位相の分離**に置き換えた。

**構造。** 前倒しは速度に依存しない定数で、飽和しない限り可換。
位相を混ぜるのは `immediate_action` だけで、それはセイバー専用。ゆえに

```
セイバー以外   t_k = (10000k − AP_0 − A) / 速度      (k, A) の2変数の族
セイバー       t   = 同期点 + (10000k − A) / 速度
```

行動値0の行動（必殺・追加攻撃）は既存の手番時刻でしか起きないので同期点を増やさない。
弱点撃破の遅延は A に負の項として畳み込む。EPは到達可能な A を変えるだけ。

| 地平 | 時刻の数 | 経路1本だけ | 観測点の被覆 |
|---|---|---|---|
| 70 AV | 215 | 99.5% | 5/5 |
| 240 AV | 8,678 | 99.9% | 28/35 |
| 300 AV | 18,516 | 99.9% | ― |

**生成経路が一意なので、「その時刻に動くための必要条件」が枝刈りに使える。**

### 14-1. 因果律と優越（実装上の要点）

- **前倒しは必殺技から来る。** 縛らないと「AV 0.836 で鷹×3」が湧く。
  手番数 → EP → 必殺回数 → 前倒し → 手番数 の循環を、
  **整数の上の不動点反復**で解く（時刻ではなく回数を回すので安い）
- **鷹×4 = 10000 はちょうど1手番ぶん。** 優越された経路を落とさないと
  一意率が 0% になる。落とすほど条件が締まる

### 14-2. 限界（既知）

- **速度に効くバフはフォフォの厄払いのみ、継続2ターン。**
  「切れない」という前提は 130 AV 程度までしか成り立たず、
  それを超えると格子が厳密でなくなる（240AVで 28/35）
- `ap = 0` の代入（ウェーブ開始・戦闘不能・復活）は未対応

### 14-3. 未了

- `budget_search.py`（予算固定の目的関数）
- 枝刈りは「手番数の上限」にとどめること。ダメージの上界に進むなら
  否定リスト #1（`S + D×T` 型）を再確認する

---

## 26. 変更履歴（v28 → v29）

### 14-0. 行動値格子の列挙（実験24）

**動機。** 目的関数を「AV予算 T の中でダメージ最大化」に変える方針
（`HANDOFF_v22` が最優先と書いたまま3版にわたって未着手）に向けて、
T の候補を列挙する。達成しうるAVは連続ではなく離散である。

| 場所 | 内容 |
|---|---|
| `exp24_av_lattice.py`（新規） | 行動値格子の上位集合を、戦闘を走らせずに列挙する |
| `../_archive/solver_docs/EXPERIMENTS_v29.md`（当時の新規文書） | 検証記録 |

`plan_search.py` は v27 の観測フック以降、変更していない。

### 14-1. AP を書き換える箇所は7つ、種類は4つ

全コードベースを走査して確認した（`check_architecture.py` の対象ではないので、
変更時はここを見直すこと）。

```
core/simulation.py:224   ap += 速度 × dt              進行（唯一の連続変化）
core/simulation.py:230   ap -= AP_THRESHOLD           手番の消費
core/context.py:515      ap  = AP_THRESHOLD           immediate_action
core/context.py:523      ap  = min(閾値, ap + 閾値×p) advance_action
core/context.py:530      ap  = max(0,   ap − 閾値×p)  delay_action
core/simulation.py:123 / 261, core/context.py:394 / 429 / 447   ap = 0（初期化）
```

`characters/` と `gear/` に `action_point` を直接触る箇所は無い。

**速度は傾きにしか現れず、AP には現れない。**
**前倒し・遅延は速度に依存しない**（`advance_action` のコメントのとおり
基礎行動値ベース）。

### 14-2. 格子が解析的になる条件と、崩れる理由

前倒し量は 2500(鷹4) と 2400(ダンス！×3) でどちらも100APの倍数、
手番の消費は −10000。したがって飽和しない限り

```
(t × 速度 + 初期AP) / 100 が整数
```

すなわち各ユニットの手番時刻は `100/速度` の等間隔格子に乗る。
1体対1体で `10000/速度` の等差数列になるのは、この特別な場合。

**崩す非線形性は2つ**（実測で163件中127件が格子から外れた）。

1. **前倒しの飽和** `min(10000, ap + 2500)`。全体前倒しは行動していない者にも
   乗る。そのときのAPは100の倍数ではないので、実効の前倒し量が半端になる
2. **即行動** `ap = 10000`。**他人の時刻を自分の位相にコピーする操作**。
   速度が通約不能なので、合併しても格子にならない

**位相が閉じているうちは解析的で、位相が混ざると閉じない。**

### 14-3. 前提（無条件の上位集合ではない）

`exp24` は速度バフ（フォフォの厄払い +12%）を**開始時の状態のまま固定**する。
現実の戦闘でこれが切れることはほぼ無い、という前提。
自由変数に戻すと偽の時刻が大量に湧く（地平64AVで 8点 → 34点）。
`--allow-spd-toggle` で切り替えられる。

### 14-4. 未了

- 300 AV への到達（時刻の数は少ないが、7体の位相を同時に持つ列挙が膨れる）
- `budget_search.py`（予算固定の目的関数）
- **当時の着手前指示:** `../_archive/solver_docs/HANDOFF_v22_search_experiments.md` /
  `../_archive/solver_docs/HANDOFF_v23_landscape.md` の否定リストを読む（v29 §記録参照）

---

## 27. 変更履歴（v27 → v28）

### 14-0. 火力の分解（段階B）— 「何発目か」で分類しない

**動機。** 段階Aで並べた8項目はすべて「**余ったもの**」だったが、
この編成のロスは「**足りなかったもの**」の形で出る。実際に 63.3 に届かない枝は
**大技を撃った時点で Mortenax Blade のデバフが敵に付いていない**。
段階Aは `enemy_buffs` 列を一度も見ていなかった（実装の抜け）。

**設計上の難所と、その解き方。** 「バフが最大まで乗っているか」を測るには
基準集合が要るが、基準集合は作れない。

- セイバーの必殺回数によるバフは**原理的に1発目には乗らない**ので、
  静的な最大集合との差分を取ると、その分が全部ノイズになる
- 人は層が揃う前でも得だと思えば撃つ。「最大まで乗っているか」は
  **目安であって判定基準ではない**
- かといって「何発目か」で分類すると、1発目と2発目は違うが3発目以降は同じ、
  という不揃いな箱を手で決めることになる

**解き方: 分類しない。** ダメージは既に乗算に分解されていて、その分解が
`dmg_coeffs` 列に載っている。「何発目か」が効くのはそれが状態の代理だからで、
**状態そのものが測れるなら順番は要らない**。実際、セイバーの必殺1発目と2発目の
違いは `boost`（5.54→6.20）と倍率の残差（6.42→7.57）として数値で出る。
刃のデバフも `vuln`（1.5→1.8）として直接見える。

| 場所 | 内容 |
|---|---|
| `exp23.parse_coeffs` / `Hit` / `collect_hits` | 攻撃1発を `攻撃力 × 倍率 × 会心 × 与ダメ × 被ダメ増 × 耐性 × 防御 × 撃破` に分解する。**倍率は残差として逆算する** |
| `exp23.FactorBest` | 技ごと・因子ごとの観測された最大値と、それを最初に実現した時刻 |
| `exp23.format_hits` | ダメージ上位の一撃について、各因子の実測・最大・実現時刻・比を並べる |
| CLI | `--hits`（既定4） |

**「欠け」の判定はしない。** 差の大きさと、その最大を実現した最も早い時刻を
並べるだけにしてある。原理的に今は乗り得ない因子にも「実現できるのは AV いくつ」
という費用が付くので、不当に減点されない。待つ価値があるかは、その費用と比の
突き合わせで決まる（人が実際にやっている判断がそのまま表になる）。

**採取した枝を全部走らせてから書式化する2周構成にした。**
因子の最大値は全枝を見終わるまで決まらないため。

### 14-1. この最大値を下界（h）に使ってはいけない

各因子の最大を掛けると「最も恵まれた1発」が出るので、
残HPをそれで割れば最低必要な発数が出る——という筋はある。しかし

**観測された最大値は上限の証明ではない。** 測っていない枝にもっと良い値が
あれば下界が過大になり、**最適解を切る**。h に使うにはキットの仕様から
真の上限を導く必要があり、それは別の作業（段階C）。
段階Bでは診断としてのみ出す。表示にもその旨を書いてある。

### 14-2. 未了

- 段階C（真の上限の導出と、h への昇格）
- v27 §14-1 の未了は据え置き

---

## 28. 変更履歴（v26 → v27）

### 14-0. 枝のダンプ（段階A）— 人の解き方を移植するための観測

**動機。** `plan_search` は空の台本から前置を伸ばす（前置の空間を歩く）が、
人は「よく知っている動かし方で1本通し、ロスを見つけて直す」（解の空間を歩く）。
段階Aは後者の第一歩で、**探索が実際に伸ばしている枝を人に見せて、
どの量が「無駄」の判定に効いているかを言葉にしてもらう**ためのもの。

判定も枝刈りもまだ入れない。**この版は観測だけを行う。**

| 場所 | 内容 |
|---|---|
| `plan_search.install_observer`（新規） | 各深さの終わりに呼ばれる診断用フック。既定 `None`。§11「観測フック」 |
| `plan_search.search()` | `pruned` / `dropped` を集めて観測子に渡す。**観測子が無ければ集めない** |
| `exp23_branch_dump.py`（新規） | 枝を採取し、時系列と「余ったもの」の内訳を書き出す |

**`exp23` が数える「余ったもの」**（人がプレイ中に目を付ける量）:
超過ダメージ（敵ごと）／EPが満タンのまま経過したAV／所有者が動かないまま
切れたバフ／対象が満タンだった回復／靭性の削りと撃破の差／SPの張り付きと枯渇／
低収穫の手番／敵手番。**下界と決着の差**も併記する。

**超過ダメージは敵ごとの総入力と最大HPの差で出す。** `enemy_state` の差分を
使わないのは、あの列が「行動が閉じた時点で書き戻す」仕様のため行順と単調に
対応しないため（実際に非単調な行が出る）。

**捨てたEPの実量は出せない。** `core/energy.gain_energy` が超過分を返り値で
返すだけで誰も集計していないため。`core/` を触らない方針を維持し、
「EPが満タンのまま経過したAV」で代用してある。**セイバーと Mortenax Blade は
超過保持枠を持つので満タン＝損失ではない**（表示で区別している）。

### 14-1. 未了

- 段階B（講評を受けて、無駄の判定に効く量を指標化する）
- 段階C（それを枝刈り規則にするか下界 h にするか。採用前に
  `log/best_search_633.txt` の全前置を一度も切らないことを機械検査する）
- v26 §14-2 の未了はすべて据え置き（`install_snap_hook` の正式フック化ほか）

---

## 29. 変更履歴（v25 → v26）

### 14-0. スコアB を `plan_search.py` に組み込んだ（段階5）

v25 まで、0行動値の閉包は `exp22_score_cost.py` の私設ビームの中にしか無かった。
**本番の探索器が閉包を使えるようにした。**

| 場所 | 内容 |
|---|---|
| `plan_search.install_score` | スコアと閉包の葉上限を固定する。`burst` のときだけ `install_snap_hook()` を掛け、`BASE_ACTION`（キット本来の行動方針）を採り、`BurstCache` を用意する |
| `plan_search._init_worker` | 引数に `score` と `closure_leaves` を追加。シナリオと同じ理由（spawn の子は import しなおす） |
| `plan_search.evaluate` | `burst` 引数。`SnapPlan` で起点を採る |
| `plan_search._add_burst`（新規） | 起点から `best_burst` を回し、B と葉の完成台本を候補に足す |
| `Candidate` | `battles` / `burst_av` / `burst_script` / `closure_leaves` を追加。`score` は**葉が勝利のときだけ** `(0, B)` を候補に加える |
| `SearchStats` | `closure_nodes` / `closure_flat` / `closure_wins` / `best_from_closure` |
| `search()` | 閉包の葉で `incumbent` を更新。末尾で最良の葉を再生して検算 |
| CLI | `--score {av,burst}`（既定 `av`）、`--closure-leaves`（既定400） |

**下界は触っていない。** B は上界を良くするだけなので、最適性の保証は無傷。

**既定経路（`--score av`）は v25 と完全に一致する。**
回帰11件・`--verify` 5件・`test_saber` 2件・`check_architecture` 12件が通り、
探索出力は2シナリオともヘッダ1行（`スコア=av` の追加）を除いて全文一致
（`../_archive/solver_docs/EXPERIMENTS_v26.md` 検証1）。

移植の忠実さは、同一台本に対する A・B・葉数を `exp21`+`best_burst` の経路と
突き合わせて確認した（28点すべて一致。同 検証2）。

### 14-1. 気をつける点（実装の註釈）

**順位キーの型を合わせる。** `plan_search` の順位は `rank_key` のタプル
（勝敗を先に見る）だが、B は撃破AV1個。葉が非勝利のときは B を使わず
A の順位に退化させる。B は「削ったHP」を持たないため。

**同点でも葉を採る。** `best` の score は自分の閉包の B を含むので、
その B を出した葉と必ず同点になる。`<` で比較すると「B が最良の節点」が
選ばれたまま残り、**報告される撃破AVが A の値（実現していない値）になる**。
実装中に実際に起きた（暫定解 76.6 に対し最良の報告が 114.0）。

**`burst` では再利用が使えない**（§11 の「スコア」）。
`stats.reused` が常に0になるのは仕様。

### 14-2. 未了

- `install_snap_hook` は依然として `core/simulation.pick_actor` の差し替え。
  **正式なフックへの置き換えは持ち越し**（v25 の註記のまま）
- 改良案ア（閉包のオーバーヘッド削減）以降は未着手
- 他シナリオでの A/B は未測定。**`4.5M×3高速` では A が勝つ**という v25 の
  測定があるので、`burst` を既定にしてはいけない

---

## 30. 変更履歴（v24 → v25）

### 15-0. 0行動値の閉包を分析層に置いた

| 場所 | 内容 |
|---|---|
| `analysis/closure.py` | `BurstSearch` / `BurstCache` / `SnapPlan` / `install_snap_hook` / `KitDefaultDriver` / `state_key` |
| `analysis/__init__.py` | 上記を公開 |
| `docs/BURST_CLOSURE.md` | 仕様。§10 が v25 の追加 |

**`BurstSearch` は総当たりの前にキット既定の手順を1本なぞって葉に記録する**
（`_default_leaf`）。これで `B <= A` が構成的に保証される。
選択肢の先頭を取るのでは保証にならない（`plan_options.py` の順序は静的で、
キットの方針を呼んで作ってはいない）。費用は起点1つあたり +1戦闘。

`install_snap_hook` は `core/simulation.pick_actor` を差し替える**暫定の措置**。
分析層がエンジンの関数を書き換えるので行儀は悪いが、`core/` のファイルには
一切触れず、差し替えた関数は元の `pick_actor` をそのまま呼ぶだけにしてある。
**v26 で `core/simulation.py` に正式なフックを設けて置き換えること。**

### 15-1. `plan_search.py` の整形とシナリオ引数

二重になっていた import と「入口」コメント節を削除。`--hp` と
`install_scenario` / `_init_worker` を追加（§11）。**挙動は変えていない**
（回帰11件・`--verify` 5件・探索結果がヘッダ1行を除いて一致）。

### 15-2. 検証記録の様式

`../_archive/solver_docs/EXPERIMENTS_v25.md` に**目的・方法・結果**の順で全件残す。
判定を先に書かない。想定が外れた点を消さない。

**時間上限を持つ実験の差分は、必ず同一コードの再実行（負の対照）と比べること。**
v25 では葉数・打切数がマシンの負荷で動くことを実測した。
実時間を測る実験では、閉包の打ち切りを葉数だけで行う（そうすると戦闘回数が
決定的になり、幅128 で 5545戦闘が3回とも一致した）。

---

## 31. 変更履歴（v23 → v24）

### 15-1. 必殺技の発動順を台本で指定できるようにした（挙動の変更）

**バグ修正ではなく表現力の追加。** 撃破AVが変わるケースがある。

v23 まで、必殺技の判定はキャラごとの真偽値だった。この形だと、同時にEP満タンに
なった2人の順番を入れ替えるのに「先に聞かれた側を保留 → もう一方が発動 →
保留した側にもう一度聞かれる」という3手が要る。ところが**3手目が来る保証が無い**。
保留の後に判定が呼ばれる契機は「本人のEPが動く / 本人のターン / 本人が被弾」の
3つしかなく、「他人が撃ち終わったので聞き直す」が存在しなかった。

実測: 4.5M×3体の台本150本で、「同時刻に複数が満タン かつ 保留した側が
その時刻に再判定されない」が **251件**。
トリビーの結界を刃の必殺技に乗せる、という基本的な組み立てが表現できていなかった。

**変更後**は「今この瞬間、誰が撃つか」を1つの決定点にした。詳細は
`docs/ULTIMATE_ORDER.md`。

| 場所 | 内容 |
|---|---|
| `BattleContext.check_ultimate()` | 引数を取らない**単一の窓口**に。満タンの味方を集め、誰が撃つかを決めて発動、を誰も撃たなくなるまで繰り返す |
| `BattleContext._fire_ultimate()`（新規） | 必殺技を1つ発動する。候補の判定は済んでいる前提 |
| `_pending_ultimates` | 廃止。行動の切れ目で満タンの味方を集め直すので、キューが要らなくなった |
| `Character.ultimate_priority`（新規） | 既定の順番。**大きいほど先**。値は各キットの `ULTIMATE_PRIORITY` |
| `Party.ultimate_order_policy`（新規） | `(candidates, ctx) -> Character | None`。`None` ならエンジンの既定 |
| `default_ultimate_order_policy` | キット方針が撃つと言った中で優先度が最大の1人。誰も居なければ `None` |
| `Plan.ultimate_order_policy` | 決定点 `ultimate_order`。台本が指定するのは**キャラ名か `None`** |
| `Plan.attach` | `ultimate_trigger_policy` の差し替えをやめ、`party.ultimate_order_policy` を差し替える |
| `script_sort_key`（新規） | 台本を辞書式に比較するキー。手に文字列と `None` が混ざるので、素の tuple 比較は `TypeError` になる。探索が同点の枝を並べるときは必ずここを通す |

**キットの方針と優先度は、どちらも既定値を決めるだけのヒューリスティック。**
候補の条件は「生存 かつ 最大EPが正で満タン」で、台本はセイバーの強化通常待ちも
優先度も無視して誰でも指名できる。行動側の合法手（`plan_options.py`）とは
性質が違う。あちらはエンジンが弾けない硬いルールなので破れない。

無限ループ対策として同一時刻の発動を16巡までに制限し、超えたら
`UltimateLoopError` で落とす。黙って打ち切ると原因から遠い場所で結果が狂う。

### 15-2. 台本の互換性

決定点の種別 `"ultimate"`（真偽値）が `"ultimate_order"`（キャラ名 or `None`）に
変わったため、**v23 以前の台本は全て無効**。`plan_search.py` の再実行が要る。

`characters/plan_options.py` は変更なし（必殺技の候補はエンジンが決めるため）。

`plan_search.py` は台本を並べ替える2箇所（`frontier.sort` / `alive.sort`）で
`script_sort_key` を使う。ここを素の `c.script` にすると、`None` と文字列の比較で
落ちる。台本を順序付ける処理を足すときは同じキーを使うこと。

### 15-3. 検証

| | 結果 |
|---|---|
| 回帰11ケース | 9件一致 / 2件変化（`刃・長期戦` 894.6→898.7、`耐久` は行の並びのみ変化しAVは151.6のまま） |
| 変化の原因 | 刃の必殺技（結界展開）が1手ぶん早く解決するようになり、直後の味方の行動でチャージが1つ多く入る。**意図した変更** |
| `test_saber.py` | 発動順が台本で指定できることを固定（`test_ultimate_order_is_plannable`） |
| 既定台本の決定点 | 4.5M×3体で 44個（`action` 14 / `ultimate_order` 30）。うち候補が2人以上なのは2個 |
| 速度 | 1戦闘 63ms（v23 と同水準） |
## 32. 変更履歴（v22 → v23）

### 14-1. セイバーの即行動の不発条件を追加（挙動の変更）

`characters/saber_kit.py`。**バグ修正であり、撃破AVが変わる。**

未消化の手番を持っている間は即行動を発動しないようにした。
条件と実装の詳細は `docs/content/characters/saber.md` §4-2 を参照。

v22 では、セイバーのターン開始フックの最中に味方が必殺技を発動して
条件を満たすと即行動が発火し、本来存在しない手番が1つ増えていた。
4,500,000×3体・`CRIT_EXPECTED` の分枝限定法の最適解は、
この経路を踏む台本で **74.0 AV**。修正後、同じ台本は **126.6 AV** になる。

**探索がバグを最適解として発見していた。** 台本探索を信用する前に
キットの正しさを確かめる必要がある、という教訓として記録する。

変更点:

| 場所 | 内容 |
|---|---|
| `check_instant_action` | `turn_action_pending` が立っていたら即行動を行わない。**SPは付与する**（条件成立そのものに紐づくため）。エッジは消費する。バフのターン消費は増えない（ターンが発生しないため） |
| `saber_on_turn_start`（新規） | 自分のターン開始で `turn_action_pending` を立てる。キットに `on_turn_start` として登録 |
| `saber_basic` / `saber_skill` / `saber_enhanced_basic` | 関数の冒頭で `turn_action_pending` を下ろす。**必殺技は下ろさない**（手番を消費しないため） |
| `saber_on_battle_start` | `turn_action_pending` の初期化 |

`collect_hooks` がキットのフックを装備より先に集めるため、
`on_turn_start` の順序は保証されている（`core/entities.py`）。

### 14-2. 回帰は全ケース一致

11ケースすべて v22 と同一。**この経路は回帰が一度も通していなかった。**
実戦闘で踏む台本が限られるため、戦闘丸ごとのケースを足す代わりに、
`test_saber.py` に判定関数そのものを固定する試験を置いた
（`test_instant_action_wasted_during_own_turn`）。

戦闘ログを使う回帰ケースを足さなかった理由:
既定の行動方針ではこの経路に到達せず、到達させるには
特定の必殺技保留パターンを持つ台本が要る。位置指定の台本は
決定点の並びが変われば不正になる（§11）ので、回帰の基準としては脆い。

### 14-3. 文書を `docs/` に分離

| 変更 | 内容 |
|---|---|
| `docs/` を新設 | `ARCHITECTURE.md` と過去の版を移動 |
| `docs/content/characters/saber.md`（当時は旧配置）を新設 | セイバーのキット仕様。**キャラ固有の内容は ARCHITECTURE から出す** |
| `check_architecture.py` | `DOC` の参照先を `docs/ARCHITECTURE.md` に変更 |

キャラの数値や条件を骨格の文書に書くと、キャラを足すたびに骨格の文書が
膨らみ、どこまでが規約でどこからが個別事情なのかが読めなくなる。
骨格側には「なぜその制約が要るか」だけを残し、数値はキャラの文書に置く。


---
