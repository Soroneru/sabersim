"""
台本探索（段階0の試作、分枝限定法つき）。

固定された1構成に対して、**撃破AVを最小化する行動列（台本）**を探す。
汎化するルールは作らない。その敵を最速で倒す手順そのものが成果物。

    python3 plan_search.py                    # 既定（幅10 + 枝刈り）
    python3 plan_search.py --width 0          # 幅無制限。枝刈りだけで探索を閉じる
    python3 plan_search.py --verify           # 台本機構が挙動を変えていないことの確認
    python3 plan_search.py --score burst      # 0行動値の閉包で順位と暫定解を作る（§スコア）
    python3 plan_search.py --party gear/data/enka/100000000_20261126T014616Z.json
                                              # Enka から取り込んだ編成で探す（enka_import.py）

出力
  log/best_plan.csv   最良の台本で戦ったときの詳細ログ
  標準出力            最良の台本、撃破AV、既定方針との差、決定点の一覧、最適性の保証の有無


下界による枝刈り（この版の主眼）
--------------------------------
経過行動値は**単調非減少**である。したがって、ある台本 P の
「決定点 len(P) が求められた時点の経過AV」は、
**P をどう延長しても決着時の行動値がそれを下回らない**ことを意味する。

    下界(P) = P.trace[len(P)].elapsed_av

既に撃破AV B の台本が手元にあるとき、下界(P) >= B なら
P の延長は**どれ一つとして B を改善しない**。P の部分木ごと切ってよい。

順位情報は潰れるが、欲しいのは最適解1本だけなので損は無い。
実測では、改善しないと確定した深い枝の評価に大半の時間を使っていた。

暫定解（incumbent）はタダで手に入る
-----------------------------------
各候補は「台本で固定した前半 ＋ キット既定で最後まで」を1戦闘走らせて評価する。
これは**それ自体が完成した1本の台本**なので、勝利していればその撃破AVを
そのまま暫定解に使える。探索の一番最初（空の台本）から下界が働く。

最適性の保証
------------
枝刈りは「改善しないと証明できた枝」だけを切る。したがって
**幅や他の上限で打ち切らずに探索が閉じ、勝利したなら、表示精度0.1 AVで最小**である
（この構成・このシナリオ・この合法手・固定乱数のもとで）。生の時刻の最小値は保証しない。
幅で切った場合はその旨を出力する。

スコア（`--score`）
-------------------
`av`（既定・従来）   節点の値は「台本で固定した前半 ＋ キット既定」1戦闘の結果だけ
`burst`（スコアB）   上に加えて、**行動値を進めずに撃てる必殺技の並べ方**を総当たりし
                     （`analysis/closure.py`）、その最良の葉の撃破AVを節点の値にする

閉包の葉は「前置 ＋ 閉包の選択列 ＋ キット既定」であり、**それ自体が完成した台本**
なので、勝っていれば暫定解にそのまま使える。B が効く経路は2つある。

    ①順位付け   幅で切るときの並べ替えを A ではなく B で行う
    ②暫定解     葉の勝利AVで incumbent を縮める

**下界は一切変えていない。** B は上界を良くするだけなので、上の最適性の保証は
そのまま成り立つ（`--score burst --width 0` でも主張は同じ）。

費用は1節点あたり数倍の戦闘。`av` と `burst` の比較は**秒ではなく戦闘数**で行うこと
（秒は閉包の deepcopy と指紋計算に引きずられ、環境で動く）。
"""

import argparse
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace

import enka_party
import hsr_sim
from analysis import (BattleMetrics, BurstCache, SnapPlan, best_burst,
                      compute_metrics, install_snap_hook, rank_key)
from characters.plan_options import action_options
from core.decisions import DEFAULT_SCOPE, DecisionScope
from core.policies import (IllegalPlanChoice, Plan, default_action_policy,
                           script_sort_key)
from core.rng import CRIT_EXPECTED, SimSettings
from core.simulation import run_simulation
from hsr_sim import build_enemies, build_party


# ============================================================
# シナリオ（探索の間ずっと固定する）
# ============================================================

MAX_TIME = 300

# 会心は必ず期待値モード。CRIT_RANDOM だと同じ台本でも結果がぶれ、比較が成立しない。
SETTINGS = SimSettings(crit_mode=CRIT_EXPECTED)

# 順位付けは analysis.rank_key が持つ（勝利は撃破AV、非勝利は削ったHP）。
# 以前はここに PENALTY_TIMEOUT / PENALTY_DEFEAT を置いて撃破AVに足していたが、
# 「10041.4」のような読めない値が台帳に並ぶうえ、倒し切れなかった戦闘どうしを
# 経過AVで並べることになっていた。時間切れは max_time で頭打ちになるので、
# その順序には意味が無い（どれだけ勝利に近づいたかを測るべき）。

# 下界の比較に使う許容誤差。結果AVは0.1丸め、Decisionの時刻は生値。
# したがって保証の対象は表示精度0.1 AVであり、同じ丸め区間内の改善は対象外。
EPS = 1e-6

BEST_CSV = "log/best_plan.csv"

INF = float("inf")

# 非勝利の葉に足す下駄。勝利した葉より必ず悪くする（`exp22_score_cost.py` と同一）。
# 閉包の葉は「前置＋選択列＋キット既定」を最後まで走らせるので大半は勝利で返る。
NON_VICTORY = 1e6

# 敵HPの上書き。None なら hsr_sim.build_enemies() をそのまま使う。
# **敵の定義そのものは hsr_sim が1箇所で持つ。** ここが持つのはHPという軸だけ。
# 敵の形（速度・flat_damage・弱点・靭性）を二重に持つと、片方だけ直したときに
# 黙って食い違う（v25 で exp19 の私設閉包を潰したのと同じ理由）。
SCENARIO_HP = None
SCENARIO_COUNT = None
SCENARIO_SPEC = None       # ウェーブつきの仕様。HPと形だけを持つ


def _apply_hp(enemies, hp):
    """単一ウェーブ（Enemy の平坦なリスト）でも多ウェーブでも同じ形で扱う。"""
    for e in enemies:
        if isinstance(e, list):
            _apply_hp(e, hp)
        else:
            e.hp = e.max_hp = float(hp)
    return enemies


def _take(enemies, count):
    """先頭から `count` 体だけ残す。多ウェーブなら各ウェーブで同じ数にする。"""
    if enemies and isinstance(enemies[0], list):
        return [_take(wave, count) for wave in enemies]
    return enemies[:count]


def _flat(enemies) -> list:
    """ウェーブの入れ子を平らにする。"""
    out = []
    for e in enemies:
        out.extend(_flat(e)) if isinstance(e, list) else out.append(e)
    return out


def _from_spec(spec) -> list:
    """
    仕様データ（HPとウェーブの形だけ）から敵を組む。

        spec = ((4_500_000, 4_500_000, 4_500_000),)          1ウェーブ3体
        spec = ((1_200_000, 1_200_000), (1_200_000,))        2ウェーブ

    **持つのはHPと形だけ。** 速度・靭性・弱点・flat_damage は `hsr_sim` から
    そのまま借りる。ここで二重に持つと、片方だけ直したときに黙って食い違う
    （`SCENARIO_HP` の註釈と同じ理由）。敵の形を変えたいなら `hsr_sim` を直す。

    仕様は**ピクル可能なタプル**であること。子プロセスへ渡すのでラムダは使えない。
    """
    waves = []
    pool = []
    for wave_index, wave in enumerate(spec):
        built = []
        for slot, hp in enumerate(wave):
            if not pool:
                pool = _flat(hsr_sim.build_enemies())
            enemy = pool.pop(0)
            enemy.name = f"W{wave_index + 1}E{slot + 1}"
            enemy.hp = enemy.max_hp = float(hp)
            built.append(enemy)
        waves.append(built)
    return waves


def install_scenario(hp=None, count=None, spec=None, max_time=None):
    """
    敵を差し替える。**探索の間ずっと固定する**（`build_enemies` を丸ごと置く）。

    3通りの与え方があり、`spec` が最も一般的。

        install_scenario(4_500_000)                  既定の形でHPだけ変える
        install_scenario(30_000_000, count=1)        1体ボスにする
        install_scenario(spec=((1_200_000,)*2,)*2)   ウェーブを組む

    `max_time` は打ち切りの行動値。**キット既定が決着するかは条件にならない**
    （順位は予算窓の中だけを読み、受理は台本自身の勝利で成立する）。
    要るのは `max_time` が測りたい予算より大きいことだけ。

    モジュール変数 `build_enemies` を差し替えるので、`evaluate` からの参照は
    自動的に切り替わる。引数を全て省くと既定（`hsr_sim`）に戻る。

    **子プロセスにはモジュール変数として伝わらない。** fork なら親の状態を
    引き継ぐが、spawn（Windows / macOS の既定）では子は import しなおすので
    100M のまま走り、**例外も出ないまま違うシナリオを測る**。
    そのために `_init_worker` があり、`search()` が `initializer` で渡す。
    **渡す軸を増やしたらここも必ず直すこと**（v34 で `count` を足したとき
    直し忘れ、子だけ3体のまま走ってプールが落ちた）。
    """
    global SCENARIO_HP, SCENARIO_COUNT, SCENARIO_SPEC, MAX_TIME, build_enemies
    SCENARIO_HP = hp
    SCENARIO_COUNT = count
    SCENARIO_SPEC = spec
    if max_time is not None:
        MAX_TIME = max_time
    if spec is not None:
        def build_enemies_from_spec(_spec=spec):
            return _from_spec(_spec)
        build_enemies = build_enemies_from_spec
    elif hp is None and count is None:
        build_enemies = hsr_sim.build_enemies
    else:
        def build_enemies_with_hp(_hp=hp, _count=count):
            enemies = hsr_sim.build_enemies()
            if _count is not None:
                enemies = _take(enemies, _count)
            return enemies if _hp is None else _apply_hp(enemies, _hp)
        build_enemies = build_enemies_with_hp
    return build_enemies


# ============================================================
# 編成（探索の間ずっと固定する）
# ============================================================

# 取り込んだ編成の JSON（enka_import.py の出力）。None なら hsr_sim.build_party。
PARTY_PATH = None


def install_party(path=None):
    """
    編成を差し替える。`install_scenario` の味方版で、同じ注意が全て当てはまる。

        install_party("gear/data/enka/100000000_20261126T014616Z.json")
        install_party()          既定（hsr_sim.build_party）に戻す

    モジュール変数 `build_party` を差し替えるので、`evaluate` や
    `ps.build_party()` を呼ぶ他のモジュールも自動的に切り替わる。

    **子プロセスにはモジュール変数として伝わらない**（spawn の子は import しなおす）。
    パスを `_init_worker` に渡し、子でもここを呼ぶこと。
    渡すのは文字列のパスだけ（JSON の中身や関数は渡さない。ピクル可能に保つため）。

    `BASE_ACTION` はキャラ名をキーにした素のパーティの方針なので、
    編成を変えたら取り直す（`install_score` が `capture_base_action` を呼ぶ）。
    """
    global PARTY_PATH, build_party
    BASE_ACTION.clear()
    if path is None:
        PARTY_PATH = None
        build_party = hsr_sim.build_party
        return build_party
    PARTY_PATH = str(path)
    enka_party.load(PARTY_PATH)      # 壊れたファイルは探索を始める前に落とす

    def build_party_from_file(_path=PARTY_PATH):
        return enka_party.build_party(_path)
    build_party = build_party_from_file
    return build_party


# ============================================================
# スコア（探索の間ずっと固定する）
# ============================================================

SCORE_MODE = "av"          # "av" | "burst"
CLOSURE_LEAVES = 400       # 閉包の葉の上限（exp22 の既定と同じ）

# キット本来の行動方針。閉包の中でロールアウトするのに要る（KitDefaultDriver）。
# **`Plan.attach` が差し替える前の関数**なので、素のパーティから採る。
BASE_ACTION: dict = {}

# 閉包の結果の表。**プロセスを跨げない**ので、ワーカごとに1つ持つ。
BURST_CACHE = None


def capture_base_action():
    if not BASE_ACTION:
        for m in build_party().members:
            BASE_ACTION[m.name] = m.action_policy or default_action_policy
    return BASE_ACTION


def install_score(mode="av", closure_leaves=CLOSURE_LEAVES):
    """
    スコアを決める。**`install_scenario` と同じく子プロセスには伝わらない**ので、
    `_init_worker` から必ず呼ぶこと。

    `burst` のときだけ `install_snap_hook()` を掛ける。`av` の経路は
    v25 以前と1バイトも変わらない（フックも掛からない）。
    """
    global SCORE_MODE, CLOSURE_LEAVES, BURST_CACHE
    if mode not in ("av", "burst"):
        raise ValueError(f"未知のスコア: {mode}")
    SCORE_MODE = mode
    CLOSURE_LEAVES = closure_leaves
    if mode == "burst":
        install_snap_hook()
        capture_base_action()
        BURST_CACHE = BurstCache()
    else:
        BURST_CACHE = None
    return SCORE_MODE


# どの決定点を探索するか（core/decisions.DecisionScope）。既定は従来の探索と同じ
# （action と ultimate_order だけ）。**子プロセスには伝わらない**ので `_init_worker` で渡す。
DECISION_SCOPE: DecisionScope = DEFAULT_SCOPE


def install_decisions(scope=None) -> DecisionScope:
    """
    探索する決定点の範囲を決める。dict（GUI の形）でも DecisionScope でもよい。
    None で既定に戻す。戻り値は入れた範囲。
    """
    global DECISION_SCOPE
    DECISION_SCOPE = DecisionScope.from_dict(scope) if scope is not None else DEFAULT_SCOPE
    return DECISION_SCOPE


def _plan(script, cls=Plan, **kw):
    """評価・閉包の葉・検算で同じ範囲の Plan を作る唯一の口。"""
    return cls(tuple(script), options_fn=action_options, scope=DECISION_SCOPE, **kw)


def _init_worker(hp, score="av", closure_leaves=CLOSURE_LEAVES, count=None,
                 spec=None, max_time=None, party=None, scope=None):
    """
    プール内の各プロセスで1度だけ呼ばれ、親と同じシナリオ・スコア・編成に揃える。

    **敵の数も渡すこと。** HP だけ渡していた頃、`count` を足したのに
    ここを直さず、子が3体・親が1体のまま走った（v34 で実際に踏んだ）。
    編成（`party`）も同じ理由で渡す。省くと子だけ hsr_sim の既定編成で走る。
    `install_score` が素のパーティの方針を採るので、編成はその前に入れる。
    """
    install_party(party)
    install_scenario(hp, count, spec, max_time)
    install_score(score, closure_leaves)
    install_decisions(scope)


# ============================================================
# 観測フック（診断専用。探索の挙動は変えない）
# ============================================================

# 各深さの終わりに呼ばれる関数。None なら何もしない。
#
# **これは診断のための覗き窓であって、探索の一部ではない。**
# 呼ばれるのは frontier が確定した後で、戻り値は使わない。したがって
# 観測子を付けても付けなくても、得られる台本・戦闘数・保証は完全に同じ。
# 親プロセスでしか呼ばれない（子は `_init_worker` で初期化され、ここは None のまま）。
#
# 渡されるもの（`exp23_branch_dump.py` が読む）:
#   depth      1始まりの深さ
#   children   その深さで伸ばした候補すべて
#   kept       次の深さへ持ち越した候補（幅で切った後）
#   dropped    幅に入りきらず捨てた候補
#   pruned     下界で部分木ごと切った**親**
#   incumbent  その時点の暫定解
BRANCH_OBSERVER = None


def install_observer(fn):
    """観測子を差し替える。`None` で外す。戻り値は直前の観測子。"""
    global BRANCH_OBSERVER
    previous, BRANCH_OBSERVER = BRANCH_OBSERVER, fn
    return previous


# ============================================================
# 1回の評価
# ============================================================

@dataclass
class Candidate:
    """1本の台本と、それで戦った結果。"""
    script: tuple
    outcome: str
    elapsed_av: float
    metrics: BattleMetrics
    trace: tuple        # Decision の列
    rows: int
    battles: int = 1            # この候補を作るのに走らせた戦闘（閉包の内側を含む）
    burst_av: float = INF       # 閉包の最良の葉の値。非勝利の葉は NON_VICTORY 以上
    burst_script: tuple = ()    # その葉の完成台本（= snap_script + 選択列）
    closure_leaves: int = 0     # 閉包が記録した葉の本数（0 なら起点を採れていない）

    @property
    def burst_victory(self) -> bool:
        """閉包の最良の葉が、そのまま走らせて勝ちきったか。"""
        return bool(self.burst_script) and self.burst_av < NON_VICTORY

    @property
    def score(self):
        """
        順位付けのキー。**昇順で最小が最良**（analysis.rank_key）。

        枝刈りには使えない。上界に使えるのは勝利した台本の撃破AVだけで、
        それは search() の incumbent が別に持っている。

        スコアB では、閉包の葉が勝っているときだけ `(0, B)` を候補に加える。
        葉が非勝利（時間切れ・全滅）なら A の順位に退化させる。B は撃破AV1個で、
        非勝利どうしを並べる「削ったHP」を持たないため（`analysis.rank_key`）。

        `min` を取っているが、`B <= A` は構成的に保証されている
        （`BurstSearch._default_leaf` がキット既定の1本を必ず葉に入れる。
        `docs/BURST_CLOSURE.md` §10）ので、実際には常に B 側が選ばれる。
        """
        key = rank_key(self.metrics)
        if self.burst_victory:
            return min(key, (0, self.burst_av))
        return key

    @property
    def complete(self) -> bool:
        """台本を使い切った先に決定点が無い＝これ以上伸ばせない。"""
        return len(self.trace) <= len(self.script)

    @property
    def bound(self) -> float:
        """
        この台本の延長がとりうる撃破AVの下界。
        次の決定点が求められた時点の経過AV。伸ばせないなら自分の値そのもの。
        """
        if self.complete:
            return self.elapsed_av
        return self.trace[len(self.script)].elapsed_av

    @property
    def full_script(self) -> tuple:
        """fallback 区間まで含めた、完成した台本。そのまま再現に使える。"""
        return tuple(d.chosen for d in self.trace)


def _av_of(result) -> float:
    """
    葉を比べるための1つの数。**非勝利は勝利より必ず悪くする。**

    `exp22_score_cost.py` の `av_of` と同じ規約にしてあるので、実験の測定値と
    突き合わせられる。`elapsed_av` は `round(_, 1)` 済み（`core/simulation.py`）。
    """
    if result.outcome == "victory":
        return float(result.elapsed_av)
    return NON_VICTORY + float(result.elapsed_av)


def evaluate(script: tuple, csv_path: str | None = None,
             burst: bool | None = None) -> Candidate:
    """
    台本を1本走らせる。

    パーティは毎回ファクトリで作り直す。キャラはモジュール変数ではないので、
    前回のHP・EP・スタックを引きずらないためにこれが必要。

    `burst`（既定は `SCORE_MODE` に従う）なら、台本を使い切った先の局面から
    0行動値の閉包を張り、葉ごとにもう1戦闘ずつ走らせて B を求める。
    """
    if burst is None:
        burst = (SCORE_MODE == "burst")
    party = build_party()
    if burst:
        plan = _plan(script, SnapPlan)
        plan.attach(party)
        party._snap_plan = plan          # install_snap_hook が見る口
    else:
        plan = _plan(script)
        plan.attach(party)
    result = run_simulation(party, build_enemies(), max_time=MAX_TIME,
                            csv_path=csv_path, settings=SETTINGS)
    cand = Candidate(
        script=tuple(script),
        outcome=result.outcome,
        elapsed_av=result.elapsed_av,
        metrics=compute_metrics(result),
        trace=tuple(plan.trace),
        rows=len(result.rows),
    )
    if burst and plan.snapshot is not None:
        cand = _add_burst(cand, plan)
    return cand


def _add_burst(cand: Candidate, plan: SnapPlan) -> Candidate:
    """
    起点から閉包を張り、B と葉の完成台本を候補に足す。

    **前置は `plan.snap_script`。** 台本を使い切ってから起点に着くまでの間に
    fallback が答えた決定点を含むので `plan.script` より長い。
    こちらを使わないと再生がずれる（v25 exp20 の失敗の原因）。
    """
    prefix = tuple(plan.snap_script)
    spent = 0

    def leaf_av(_ctx, choices):
        """葉1本につき1戦闘。前置を知っているのは呼び出し側だけなのでここで作る。"""
        nonlocal spent
        spent += 1
        try:
            party = build_party()
            leaf_plan = _plan(prefix + tuple(choices))
            leaf_plan.attach(party)
            return _av_of(run_simulation(party, build_enemies(),
                                         max_time=MAX_TIME, settings=SETTINGS))
        except IllegalPlanChoice:
            return INF

    # 打ち切りは葉の本数だけで行う。時間で打ち切ると戦闘数が非決定的になり、
    # 設定どうしの比較が成立しない（../_archive/solver_docs/HANDOFF_v26_scoreB.md §5-1）。
    b = best_burst(plan.snapshot, action_options, BASE_ACTION,
                   cache=BURST_CACHE, evaluate=leaf_av,
                   leaf_limit=CLOSURE_LEAVES, time_limit=INF, dedup=True)

    # 単位を揃える。閉包の中で撃破に至った葉だけ `ctx.current_time` の生値で
    # 返るので、`BattleResult.elapsed_av` と同じ丸めに落とす。
    av = round(b.av, 1) if b.av < INF else INF
    return replace(cand,
                   battles=cand.battles + spent,
                   burst_av=av,
                   burst_script=(prefix + tuple(b.choices)) if av < INF else (),
                   closure_leaves=b.leaves)


# ============================================================
# 探索
# ============================================================

@dataclass
class SearchStats:
    battles: int = 0         # 実際に走らせた戦闘の回数（閉包の内側を含む）
    reused: int = 0          # 親と同一と分かって走らせずに済んだ枝
    pruned: int = 0          # 下界で切った枝（部分木ごと）
    dropped: int = 0         # 幅に入りきらず捨てた候補
    truncated: bool = False  # 上限で未解決の候補を残したか（最適性の保証が消える）
    depth: int = 0
    closure_nodes: int = 0   # 閉包の葉を1本以上記録できた節点
    closure_flat: int = 0    # そのうち B が A を改善しなかった節点
    closure_wins: int = 0    # 閉包の葉が暫定解を縮めた回数
    best_from_closure: bool = False   # 最良が閉包の葉だったか
    stopped_by: str | None = None     # 何で打ち切ったか。None / "battles" / "time" / "depth"


def _fmt_av(av: float) -> str:
    if av >= INF:
        return "―"
    if av >= NON_VICTORY:
        return f"非勝利({av - NON_VICTORY:.1f})"
    return f"{av:.1f}"


def _take_burst(cand: Candidate, stats: SearchStats, incumbent: float,
                best_leaf: tuple | None):
    """
    閉包の葉を暫定解に反映する。**葉は実際に走らせた1戦闘の結果**なので、
    勝っていればその撃破AVを上界に使ってよい（下界は触らない）。
    """
    if cand.closure_leaves:
        stats.closure_nodes += 1
        if not (cand.burst_av < cand.elapsed_av):
            stats.closure_flat += 1
    if cand.burst_victory and cand.burst_av < incumbent - EPS:
        incumbent = cand.burst_av
        best_leaf = (cand.burst_av, cand.burst_script)
        stats.closure_wins += 1
    return stats, incumbent, best_leaf


def search(width: int = 10, max_depth: int = 200,
           max_battles: int = 100_000, verbose: bool = True,
           workers: int | None = None, max_seconds: float | None = None,
           evaluator=None, width_selector=None):
    """
    台本を1手ずつ伸ばす。各深さで、
      1. 下界が暫定解以上の候補は部分木ごと切る（枝刈り）
      2. 残りを伸ばして評価する。勝てば暫定解を更新する
      3. width が正なら、上位 width 本だけ次の深さへ持ち越す

    `max_seconds` は壁時計での打ち切り。**既定は None（無効）。**
    有効にすると結果が機械の速さと負荷に依存し、不変条件8「回帰は決定的」が
    成り立たなくなる。比較の指標は戦闘数のままにすること（v26 の作法）。
    **門は深さの切れ目に置く**ので、超過はその層1つぶんになる。
    """
    # 別算法は戦闘の回し方と幅選抜だけを差し替えられる。既定値は従来の
    # `evaluate` と上位切りなので、scoreA / scoreB の意味論は変わらない。
    # `beam/fingerprint` がこの口を使う。算法名は bench 側で分ける。
    evaluator = evaluate if evaluator is None else evaluator

    stats = SearchStats()
    began = time.perf_counter()
    seen = set()
    burst_mode = (SCORE_MODE == "burst")

    root = evaluator(())
    stats.battles += root.battles
    seen.add(root.script)

    best = root
    # 暫定解は「勝てた台本」からしか取れない。負ける台本の値で枝を切ってはいけない。
    incumbent = root.elapsed_av if root.outcome == "victory" else float("inf")
    # 閉包の葉で得た最良。葉は「前置＋選択列＋キット既定」で完成しているので、
    # 勝っていればそのまま答えになる（探索の最後に1回だけ再生して検算する）。
    best_leaf: tuple | None = None
    stats, incumbent, best_leaf = _take_burst(root, stats, incumbent, best_leaf)

    if verbose:
        limit = "無制限" if width <= 0 else str(width)
        scenario = "hsr_sim 既定" if SCENARIO_HP is None else f"HP={SCENARIO_HP:,}"
        if PARTY_PATH is not None:
            print(f"編成ファイル: {PARTY_PATH}")
        print(f"探索開始  幅={limit}  スコア={SCORE_MODE}  シナリオ={scenario}  "
              f"既定方針の撃破AV={root.elapsed_av} "
              f"({root.outcome})  決定点={len(root.trace)}")
        if burst_mode:
            print(f"  閉包の葉の上限={CLOSURE_LEAVES}  "
                  f"根の閉包: 葉{root.closure_leaves} B={_fmt_av(root.burst_av)}")

    frontier = [root]
    
    # プロセスプールを立ち上げる。
    # initializer でシナリオを渡すのは、spawn の子がモジュールを import しなおして
    # SCENARIO_HP を失うため（install_scenario の註釈）。スコアも同じ理由で渡す。
    with ProcessPoolExecutor(max_workers=workers,
                             initializer=_init_worker,
                             initargs=(SCENARIO_HP, SCORE_MODE,
                                       CLOSURE_LEAVES, SCENARIO_COUNT,
                                       SCENARIO_SPEC, MAX_TIME,
                                       PARTY_PATH, DECISION_SCOPE)) as executor:
        for depth in range(max_depth):
            # 時間の門は**層の頭**に置く。1層は並列評価でまとめて走るので、
            # 途中では切れない。超過はその層1つぶん。
            if (max_seconds is not None
                    and time.perf_counter() - began >= max_seconds):
                stats.truncated = True
                stats.stopped_by = "time"
                if verbose:
                    print(f"  時間の上限 {max_seconds}秒 に達したので打ち切る")
                break
            stats.depth = depth + 1
            frontier.sort(key=lambda c: (c.bound, c.score, script_sort_key(c.script)))

            children = []
            stopped = False
            scripts_to_evaluate = [] # 並列評価するスクリプトを貯めるリスト
            pruned_here = []         # 観測子に渡すだけ。付けていなければ空のまま

            for parent in frontier:
                if parent.complete:
                    continue
                if parent.bound >= incumbent - EPS:
                    stats.pruned += 1        # この親の部分木は丸ごと改善しない
                    if BRANCH_OBSERVER is not None:
                        pruned_here.append(parent)
                    continue

                decision = parent.trace[len(parent.script)]
                for option in decision.options:
                    child_script = parent.script + (option,)
                    if child_script in seen:
                        continue
                    seen.add(child_script)

                    if option == decision.chosen and not burst_mode:
                        # 決定が1つも変わらないので同じ戦闘。親の結果をそのまま使う。
                        #
                        # **スコアBではこの近道が使えない。** 起点は
                        # `len(script)` で決まる（`SnapPlan.maybe_snapshot`）ので、
                        # 台本が1手伸びると起点が次のフレームへ移る。
                        # A は同じでも B は別物になる。
                        child = replace(parent, script=child_script, battles=0)
                        stats.reused += 1
                        children.append(child)
                    else:
                        if stats.battles + len(scripts_to_evaluate) >= max_battles:
                            if verbose:
                                print(f"  戦闘回数の上限 {max_battles} に達したので打ち切る")
                            stats.truncated = True
                            stats.stopped_by = "battles"
                            stopped = True
                            break
                        
                        # 評価対象としてリストに追加
                        scripts_to_evaluate.append(child_script)
                
                if stopped:
                    break
            
            # --- 並列評価の実行 ---
            if scripts_to_evaluate:
                # executor.map を使って評価関数をマルチプロセスで一括実行
                evaluated_children = list(executor.map(evaluator, scripts_to_evaluate))
                children.extend(evaluated_children)
            
            # --- best と incumbent の事後更新 ---
            for child in children:
                stats.battles += child.battles
                if child.outcome == "victory" and child.elapsed_av < incumbent:
                    incumbent = child.elapsed_av
                stats, incumbent, best_leaf = _take_burst(
                    child, stats, incumbent, best_leaf)
                if child.score < best.score:
                    best = child
                    
            if not children:
                break

            # 評価の途中で暫定解が縮んでいることがあるので、持ち越す前にもう一度篩う
            alive = [c for c in children
                     if not c.complete and c.bound < incumbent - EPS]
            stats.pruned += len(children) - len(alive)

            dropped_here = ()
            if width > 0 and len(alive) > width:
                if width_selector is None:
                    alive.sort(key=lambda c: (c.score, c.bound,
                                              script_sort_key(c.script)))
                    kept, dropped_here = alive[:width], tuple(alive[width:])
                else:
                    kept, dropped = width_selector(tuple(alive), width)
                    kept, dropped_here = list(kept), tuple(dropped)
                    if len(kept) != width or len(kept) + len(dropped_here) != len(alive):
                        raise AssertionError(
                            "width_selector は全候補を kept/dropped に分けること")
                stats.dropped += len(alive) - width
                stats.truncated = True
                alive = kept

            frontier = alive

            # 観測子は frontier が確定した後に呼ぶ。戻り値は使わないので、
            # 付けても探索の結果・戦闘数・保証は一切変わらない。
            if BRANCH_OBSERVER is not None:
                BRANCH_OBSERVER(depth=depth + 1, children=tuple(children),
                                kept=tuple(frontier), dropped=dropped_here,
                                pruned=tuple(pruned_here), incumbent=incumbent)

            if verbose:
                tail = ""
                if burst_mode:
                    tail = (f"  閉包={stats.closure_nodes}"
                            f"(空{stats.closure_flat})  暫定解={_fmt_av(incumbent)}")
                print(f"  深さ{depth + 1:>3}  伸ばした={len(children):>4}  "
                      f"生存={len(frontier):>4}  枝刈り累計={stats.pruned:>5}  "
                      f"戦闘累計={stats.battles:>5}  暫定最良AV={best.elapsed_av}"
                      f"{tail}")

            if stopped or not frontier:
                break
        else:
            # 深さ上限による終了は探索の完了ではない。max_depth=0 では
            # 根だけが残るので、既に改善不能な候補かどうかもここで確認する。
            if any(not c.complete and c.bound < incumbent - EPS for c in frontier):
                stats.truncated = True
                stats.stopped_by = "depth"

    # 閉包の葉が最良なら、その完成台本を1回だけ**素の `Plan` で再生**して
    # 候補に作り直す。指標とCSVが要るのに加え、**再生の検算を兼ねる**
    # （葉のAVと再生のAVが食い違ったら、前置の作り方が壊れている）。
    if best_leaf is not None:
        leaf_av, leaf_script = best_leaf
        replayed = evaluate(leaf_script, burst=False)
        stats.battles += replayed.battles
        if abs(replayed.elapsed_av - leaf_av) > EPS or replayed.outcome != "victory":
            raise AssertionError(
                f"閉包の葉が再生できない: 葉={leaf_av} "
                f"再生={replayed.elapsed_av}({replayed.outcome})")
        # **同点でも葉を採る。** `best` の score は自分の閉包の B を含むので、
        # その B を出した葉と必ず同点になる。`<` にすると「B が最良の節点」が
        # 選ばれたまま残り、報告される撃破AV が A の値（実現していない値）になる。
        if replayed.score <= best.score:
            best = replayed
            stats.best_from_closure = True

    return best, root, incumbent, stats


# ============================================================
# 検証
# ============================================================

FINGERPRINT_COLUMNS = ("elapsed_av", "actor", "action", "target",
                       "damage", "extra_damage", "sp_after", "energy_after")


def _fingerprint(result) -> tuple:
    return (result.outcome, result.elapsed_av,
            tuple(tuple(str(r.get(col, "")) for col in FINGERPRINT_COLUMNS)
                  for r in result.rows))


def _run_plain():
    """Plan を取り付けずに走らせる（キット本来の方針そのもの）。"""
    return run_simulation(build_party(), build_enemies(),
                          max_time=MAX_TIME, settings=SETTINGS)


def _run_with_plan(script):
    party = build_party()
    plan = _plan(script)
    plan.attach(party)
    result = run_simulation(party, build_enemies(), max_time=MAX_TIME, settings=SETTINGS)
    return result, plan


def verify() -> bool:
    """
    台本機構そのものが挙動を変えていないこと、
    および下界が下界として成立することを確認する。
    """
    ok = True

    plain = _run_plain()
    base_fp = _fingerprint(plain)
    print(f"  基準（Plan 無し）        {plain.outcome} AV={plain.elapsed_av} "
          f"行数={len(plain.rows)}")

    empty_result, empty_plan = _run_with_plan(())
    same = _fingerprint(empty_result) == base_fp
    ok = ok and same
    print(f"  1. 空の台本              {'一致' if same else '不一致'}  "
          f"AV={empty_result.elapsed_av} 決定点={len(empty_plan.trace)}")

    written = empty_plan.script_choices
    replay_result, replay_plan = _run_with_plan(written)
    same = _fingerprint(replay_result) == base_fp
    all_scripted = all(d.from_script for d in replay_plan.trace)
    ok = ok and same and all_scripted
    print(f"  2. 既定方針の書き起こし    {'一致' if same else '不一致'}  "
          f"AV={replay_result.elapsed_av} 台本長={len(written)} "
          f"全区間が台本由来={'はい' if all_scripted else 'いいえ'}")

    try:
        _run_with_plan(["ultimate"])
        raised = False
    except IllegalPlanChoice:
        raised = True
    ok = ok and raised
    print(f"  3. 不正な手の検出          {'例外を投げた' if raised else '素通りした'}")

    consistent = all(d.chosen in d.options for d in empty_plan.trace)
    ok = ok and consistent
    print(f"  4. 選択肢と選択の整合      {'一致' if consistent else '不一致'}")

    # 下界の性質: 決定点の時刻は単調非減少で、決着時の行動値を超えない
    times = [d.elapsed_av for d in empty_plan.trace]
    monotone = all(a <= b + EPS for a, b in zip(times, times[1:]))
    within = all(t <= empty_result.elapsed_av + EPS for t in times)
    ok = ok and monotone and within
    print(f"  5. 下界の性質              {'単調非減少' if monotone else '減少あり'} / "
          f"{'決着AV以下' if within else '決着AVを超過'}")

    print("すべて通過" if ok else "問題あり")
    return ok


# ============================================================
# 出力
# ============================================================

def report(best: Candidate, root: Candidate, stats: SearchStats, seconds: float):
    print()
    print("=" * 70)
    print("最良の台本")
    print("=" * 70)
    print(f"  撃破AV     {best.elapsed_av}  ({best.outcome})")
    print(f"  既定方針   {root.elapsed_av}  ({root.outcome})")
    diff = root.elapsed_av - best.elapsed_av
    pct = diff / root.elapsed_av * 100 if root.elapsed_av else 0.0
    print(f"  差         {diff:+.1f} AV  ({-pct:+.1f}%)")
    print()
    m = best.metrics
    print(f"  進捗       {m.progress:.1%}  オーバーキル {m.overkill:,.0f}"
          f"  最低HP {m.ally_min_hp_ratio:.1%}  戦闘不能{m.deaths}人")
    print(f"  行動       通常{m.basic_count} 強化通常{m.enhanced_basic_count}"
          f" スキル{m.skill_count} 必殺{m.ultimate_count}"
          f" 追撃{m.follow_up_count}  SP最小{m.sp_min}")
    print()
    if stats.truncated:
        print("  ⚠ 幅・深さ・戦闘回数・時間の上限で未解決の候補が残るため、")
        print("    これが最小である保証はありません")
        print("    --width 0 にし、他の上限にも達せず枝刈りだけで閉じるか確かめてください")
    elif best.outcome != "victory":
        print("  探索を閉じましたが、時間上限内に勝利する台本はありませんでした。")
        print("  勝利していないため、最小の撃破AVは報告しません。")
    else:
        print("  ✓ 幅で候補を捨てていません。切った枝はすべて")
        print("    「下界が暫定解以上＝改善しないと証明できた」ものだけです。")
        print("    この構成・シナリオ・合法手・固定乱数では、表示精度0.1 AVで最小です。")
        print("    丸める前の時刻の最適性は保証していません。")
    print()
    print(f"  戦闘 {stats.battles} 回 / {seconds:.1f} 秒"
          f"（再利用 {stats.reused} 枝、枝刈り {stats.pruned} 枝、深さ {stats.depth}）")
    if SCORE_MODE == "burst":
        print(f"  閉包 {stats.closure_nodes} 節点"
              f"（うち A を改善せず {stats.closure_flat}）"
              f"  葉が暫定解を縮めた回数 {stats.closure_wins}")
        print("  ⚠ 戦闘数には閉包の内側を含みます。並列実行では BurstCache が")
        print("    ワーカごとになるため、逐次（--workers 1）の測定値とは一致しません")
    print()
    print(f"  探索で固定した前半（決定点{len(best.script)}個）")
    print(f"    {list(best.script)}")
    if stats.best_from_closure:
        print("    ↑ この台本は**閉包の葉**（前置 ＋ 0行動値で撃った必殺技の並び）です。")
        print("      ビームが伸ばした前置より長く、全区間が台本由来になります")
    print(f"  完成した台本（{len(best.full_script)}個。これだけで再現できる）")
    print(f"    {list(best.full_script)}")
    print()
    print("  決定点の一覧（* は台本を使い切った後の自動選択）")
    print(_describe(best))
    print()

    evaluate(best.script, csv_path=BEST_CSV, burst=False)
    print(f"  詳細ログを書き出しました -> {BEST_CSV}")


def _describe(cand: Candidate) -> str:
    lines = []
    for d in cand.trace:
        mark = " " if d.index < len(cand.script) else "*"
        others = [o for o in d.options if o != d.chosen]
        alt = f"   （他に選べた: {others}）" if others else ""
        lines.append(f"   {mark}{d.index:>3}  AV={d.elapsed_av:>6.1f}  {d.actor:<14} "
                     f"{d.kind:<8} {str(d.chosen):<14}{alt}")
    return "\n".join(lines)


# ============================================================
# 入口
# ============================================================

def main():
    parser = argparse.ArgumentParser(description="台本（行動列）の探索。下界で枝を刈る")
    parser.add_argument("--width", type=int, default=10,
                        help="各深さで残す本数。0で無制限（既定10）")
    parser.add_argument("--max-depth", type=int, default=200, help="伸ばす決定点の上限")
    parser.add_argument("--max-battles", type=int, default=1_000_000_000, help="戦闘回数の上限")
    parser.add_argument("--hp", type=int, default=None,
                        help="敵1体あたりのHPを上書きする（未指定で hsr_sim の既定）")
    parser.add_argument("--score", choices=("av", "burst"), default="av",
                        help="節点の値。av=従来 / burst=0行動値の閉包（既定av）")
    parser.add_argument("--closure-leaves", type=int, default=CLOSURE_LEAVES,
                        help=f"閉包の葉の上限（既定{CLOSURE_LEAVES}。--score burst のみ）")
    parser.add_argument("--verify", action="store_true", help="台本機構の検証だけ行う")
    parser.add_argument("--quiet", action="store_true", help="途中経過を出さない")
    parser.add_argument("--workers", type=int, default=None,
                        help="並列実行するプロセス数（未指定でCPUコア数）")
    parser.add_argument("--party", default=None,
                        help="編成の JSON（enka_import.py の出力）。未指定で hsr_sim の既定編成")

    args = parser.parse_args()

    # 編成は install_score より先に入れる（素のパーティの方針をここから採るため）
    if args.party is not None:
        install_party(args.party)
        print(enka_party.format_report(args.party))
        print()
    if args.hp is not None:
        install_scenario(args.hp)
    install_score(args.score, args.closure_leaves)

    if args.verify:
        print("台本機構の検証")
        raise SystemExit(0 if verify() else 1)

    started = time.perf_counter()
    best, root, _incumbent, stats = search(
        width=args.width, max_depth=args.max_depth,
        max_battles=args.max_battles, verbose=not args.quiet,
        workers=args.workers)
    report(best, root, stats, time.perf_counter() - started)


if __name__ == "__main__":
    main()
