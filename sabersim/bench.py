"""
`bench.py` — 探索アルゴリズムを統一的に評価する器。

なぜ要るのか
------------
**v25 以降の判定は長らく「4.5M×3 で 63.3 に到達するか」の1本だけだった。**
幅88 も戦闘1,567 もその1シナリオの値で、しかも `log/best_search_633.txt` という
**答えを見ながら**道具を設計している。過学習していないと言える根拠が無い。

さらに、比べてきたのは常に2つだけだった。遡ればスコアA・B・C・D、
budget_search の組の作り方4種と、算法はもっとある。**同じ土俵が無かった。**

この器が決めるのは**入口と出口だけ**で、算法の中身には一切踏み込まない。
書き方の指針は `docs/ALGORITHM_INTERFACE.md`。

    python3 bench.py --list                    登録済みの算法とシナリオ
    python3 bench.py --smoke                   全算法が動くかだけ見る（短い）
    python3 bench.py --battles 3000            調整用シナリオで比べる
    python3 bench.py --held-out                保留組も回す（最後に一度だけ）

共通の指標
----------
**戦闘回数を固定して、その中で到達できた最良の決着AVを見る。**

「既知最良に到達するまでの戦闘数」にすると、シナリオごとに正解を先に求める
必要があり、そこが一番重い。順序を逆にすれば**正解を知らないシナリオでも測れる**。
新しい編成に持っていってもそのまま動く。

出力は1つの数字にしない。**勝敗が入れ替わる行を探すためのもの**である。
平均で速い算法を選びに行くと、また別の過学習をするだけになる。
"""

import argparse
import time
from dataclasses import dataclass, field

from core.entities import AP_THRESHOLD
import budget_search as bs
import fingerprint_beam as fb
import plan_search as ps


# ============================================================
# 算法の共通の形
# ============================================================

@dataclass
class Outcome:
    """
    算法が返すもの。**`best_av` は実際に再生して確認できる値であること。**
    下界や推定値を返さない（比較が意味を失う）。

    順位は**辞書式 `(remaining_hp, best_av)`** で付ける。どちらも小さいほど良い。

        remaining_hp = 0   地平内に倒し切った。決着AVで比べる
        remaining_hp > 0   倒せない。**残HPの小ささ**＝出せたダメージで比べる

    `max_time` を一律 300 にしたことで「300 内には勝てない」シナリオが生まれる。
    そこでは勝敗が全く動かないので、決着AVだけでは行が丸ごと死ぬ。
    残HPを第1項に置くと、勝てる行と勝てない行が**同じ順序**の上に乗る。
    """
    best_av: float | None = None      # 地平内に倒せたときの決着AV。無ければ None
    battles: int = 0                  # 実際に使った戦闘数
    script: tuple | None = None       # 報告している台本
    remaining_hp: float | None = None # 地平での残HP。**超過ダメージを数えない**
    meta: dict = field(default_factory=dict)

    def rank_key(self):
        """辞書式の順位。測れていないものは最下位に置く。"""
        hp = float("inf") if self.remaining_hp is None else self.remaining_hp
        av = float("inf") if self.best_av is None else self.best_av
        return (hp, av)


class BattleBudget:
    """
    戦闘回数の配給係。**算法はこれを通してのみ戦闘を回す。**

    自前で `run_simulation` を呼ぶと戦闘数が数えられず、比較が壊れる。
    上限に達したら `OutOfBattles` を投げるので、算法は**その時点の最良を返して
    打ち切る**こと（途中で止められることを要求する）。

    `seconds` を与えると壁時計でも打ち切る。**既定は None（無効）。**

    **戦闘数は正準の指標のまま。** 壁時計は実装言語・並列度・機械の負荷で動くので
    算法どうしの比較には使えない（v26 の作法）。時間の門は
    「スイープで1構成にかけてよい時間」のような**運用上の予算**を表すためだけにあり、
    有効にすると同じ入力でも結果が変わって不変条件8「回帰は決定的」が成り立たない。
    """

    class OutOfBattles(Exception):
        pass

    def __init__(self, limit, seconds=None):
        self.limit = limit
        self.seconds = seconds
        self.used = 0
        self.began = time.time()

    def take(self, n=1):
        """戦闘を n 回ぶん使う。足りなければ投げる。"""
        if self.used + n > self.limit:
            raise BattleBudget.OutOfBattles()
        self.used += n

    def left(self):
        return self.limit - self.used

    def seconds_left(self):
        """残り時間。時間の門が無ければ None。"""
        if self.seconds is None:
            return None
        return max(0.0, self.seconds - (time.time() - self.began))


# ============================================================
# シナリオ台帳
# ============================================================

@dataclass
class Scenario:
    """
    敵の仕様。**編成を一切参照しない**（天下り式に与える）。

    キット既定が決着するかは条件にならない。順位は予算窓の中だけを読み、
    受理は台本自身の勝利で成立するので、既定が時間切れでも測れる。
    **既定が時間切れになる領域でも動く算法にしか興味が無い**ので、これは条件を
    緩めているのではなく、測りたい対象をそこに定めている。

    `max_time` は**一律 300**。原作で 300 が一区切りになるためで、シナリオごとに
    伸ばさない。伸ばすと「300 を超えてよいなら勝てる」台本が混ざり、行どうしが
    別の問題を解いた結果になる。**300 内に勝てないシナリオは、算法の優劣ではなく
    シナリオ側の設定で全滅する**ので、HP はその中で決着しうる水準に置くこと。
    """
    name: str
    spec: tuple                # ((HP, HP, ...), (HP, ...))  ウェーブの並び
    max_time: float = 300.0
    budget_t: float | None = None        # 予算T。**厳密な時刻**（§Tの持ち方）
    held_out: bool = False               # 調整に使わない。最後に一度だけ
    note: str = ""
    best_known_av: float | None = None   # 表示用の既知最良。**判定には使わない**
    # T の作り方。既定は記録値の丸め区間の上端（安全だが 0.05 緩い）。
    # 構造的に意味のある時刻が分かっていて、かつ**そこで到達することを実測した**
    # シナリオだけ "enemy_first_turn" を指定する。
    budget_from: str = "snap"

    def install(self):
        ps.install_scenario(spec=self.spec, max_time=self.max_time)
        return ps.build_enemies

    def budget(self):
        """
        予算T（**厳密値**）。記録値 `best_known_av` から格子に合わせて作る。

        **`install()` の後に呼ぶこと。** 手番時刻をエンジンから実測するため、
        敵が据わっていないと測れない。一度作ったら覚える。
        """
        if self.budget_t is None and self.budget_from == "enemy_first_turn":
            self.budget_t = enemy_first_turn()
        if self.budget_t is None and self.best_known_av is not None:
            self.budget_t = snap_budget(self.best_known_av)
        return self.budget_t

    def total_hp(self):
        return sum(sum(wave) for wave in self.spec)

    def shape(self):
        return " + ".join("×".join(f"{hp/1e6:g}M" for hp in wave)
                          for wave in self.spec)


# ============================================================
# 予算Tの持ち方 — **測定結果を転記しない**
#
# T は「いつまでに倒すか」を問う**厳密な時刻**である。ところが v34 までの台帳は
# `best_known_av`（＝ログ由来で 0.1 に丸められた**測定結果**）をそのまま T に
# 使っていた。結果をパラメータとして使い回したことになり、転記の時点で精度が落ちる。
#
# 落ちた精度は探索を静かに壊す。時間フィルターは生の値で比べるので
# （`budget_search.py:565`）、
#
#     probe["elapsed"] = 63.29113924...  >  63.2911 + 1e-6      → 刈られる
#
# となり、**敵の初回手番そのものが丸ごと消える**。既知の最適解はまさにその瞬間に
# 撃つので、解が構造的に到達不能になる（実測: 切り詰め T は 950戦闘で木が枯れて
# 76.6 止まり、厳密 T は 1,693戦闘で 63.3 に到達）。
#
# 受理は `round(budget, 1)` で丸め同士、刈りは生同士と、**比較はそれぞれ内部では
# 一貫している**。壊れていたのは T 自身だった。したがってフィルターを緩める必要は
# 無く（緩めれば刈りが減って遅くなる）、**T を厳密に持てばよい**。
#
# 敵の初回手番は `COMBAT_THEORY` 定理6.8 の「資源を要求せず必ず訪れる」特異点で、
# 味方の編成を変えても不変。式で書けば精度も由来も残る。
# ============================================================

LOG_QUANTUM = 0.1               # `core/context.py:184` がログに書くときの粒度


def enemy_first_turn():
    """
    敵の初回手番。`COMBAT_THEORY` 定理6.8 の「資源を要求せず必ず訪れる」特異点で、
    **味方の編成を変えても不変**。

    **手で模型を作らない。** 初期APは遺物の前倒しや秘技で決まるので
    `measure_start()` でエンジンから実測する（`exp24` の註釈）。速度は `hsr_sim` が
    1箇所で持つものをそのまま読む（二重に持たない）。
    """
    start = bs.measure_start()
    return min((AP_THRESHOLD - ap) / spd
               for ap, spd in zip(start["enemy_ap"], start["enemy_spd"])
               if spd > 0)


def first_ally_turn():
    """
    最初の味方の手番。**どの台本もこれより早くは何もできない**ので、
    決着AVの下界として使える（`COMBAT_THEORY` 定理2.1、前倒し A=0）。

    **神託ではない。** `measure_start()` が返す開始APと速度から決まるので、
    編成・装備を振れば一緒に動く。既知最良を読んでいないことが要点で、
    ここを `best_known_av` から作ると `ALGORITHM_INTERFACE` §5-1 に反する。

    前倒しを受ければこれより早く動けるが、**前倒しは誰かが行動して初めて起きる**
    ので、最初の1手はこの時刻を下回らない。
    """
    start = bs.measure_start()
    return min((AP_THRESHOLD - ap) / spd
               for ap, spd in zip(start["ally_ap"], start["spd_on"])
               if spd > 0)


def snap_budget(recorded):
    """
    記録された決着AV（0.1 に丸めた**測定結果**）から、既知解を排除しない T を作る。

    記録値 R が意味するのは「生の決着時刻 τ が `[R−0.05, R+0.05)` にある」ことだけで、
    **τ が区間のどこかは分からない**。したがって τ ≤ T を保証できる最小の T は
    区間の上端しかない。

    **区間内の格子点に寄せてはいけない。** 一度そう書いて `1.2M×2×2波` を壊した。
    区間 `[41.35, 41.45)` にフォフォの初回手番 41.381593 があるので寄せたところ、
    τ はそれより後ろだったため既知解が排除され、
    到達 41.4/510戦闘 が 不到達 84.0/136戦闘 に落ちた。
    **格子点があることは、τ がそこにある証拠ではない。**

    τ を厳密に知るには `BattleResult` が生の値を持つ必要がある
    （丸めているのは `core/simulation.py:187`）。それが入るまでここは 0.05 だけ緩い。
    構造的に意味のある時刻が分かっているシナリオは `budget_t` で明示的に上書きする。
    """
    if recorded is None:
        return None
    return recorded + LOG_QUANTUM / 2


# HPは絶対値で天下り式に置く。**編成から逆算しない。**
# 編成を変えるたびに台帳が動くと、比較の土台にならない。
# `budget_t` は**記録値ではなく厳密値**。`Scenario.__post_init__` が
# `best_known_av` から `snap_budget` で作る。記録値を直接 T にしない。
SCENARIOS = [
    # 敵の初回手番 63.291139 が T。T は編成非依存の構造値であり、
    # 原作仕様修正後に到達不能になっても変更しない。
    Scenario("4.5M×3", ((4_500_000,) * 3,), 300.0, None, False,
             "基準。v25 以降の全ての測定がこれ", best_known_av=126.7,
             budget_from="enemy_first_turn"),
    Scenario("8M単体", ((8_000_000,),), 300.0, None, False,
             "単体高HP。超過ダメージが散らない", best_known_av=63.1),
    Scenario("1.2M×2×2波", ((1_200_000,) * 2,) * 2, 300.0, None, False,
             "ウェーブ跨ぎ。閉包がウェーブを越える", best_known_av=41.4),
    Scenario("30M単体", ((30_000_000,),), 300.0, None, False,
             "キット既定は届かない領域。**算法の価値が出る場所**"),
    Scenario("900k×3", ((900_000,) * 3,), 300.0, None, True,
             "短期決戦。最初のバースト瞬間で決着し、蓄積期が無い", best_known_av=41.4),
    Scenario("3M×3×2波", ((3_000_000,) * 3,) * 2, 300.0, None, True,
             "ウェーブ跨ぎの高HP。保留組"),
]

BY_NAME = {s.name: s for s in SCENARIOS}


# ============================================================
# 既存の算法を共通の形に包む
#   **中の算法には触らない。** 同値性を壊さないため、戻り値の形だけ直す。
# ============================================================

def _measure_final_hp(scenario, script):
    """
    台本を1回だけ再生して、**地平での残HP**を測る（超過ダメージは数えない）。

    探索の外側の観測なので戦闘数に計上して返す。`budget.take()` を通さないのは、
    これが算法の探索ではなく**器の測定**だからで、混ぜると算法どうしの
    戦闘数が比べられなくなる。`meta["measure_battles"]` に出す。
    """
    if script is None:
        return None, 0
    result, _plan = bs.evaluate(tuple(script))
    return bs.remaining_hp_at(result, scenario.max_time, bs.enemy_capacity()), 1


def _run_plan_search(scenario, budget, params):
    """スコアA / スコアB。撃破AVを直接最小化する。"""
    scenario.install()
    ps.install_score(params.get("score", "av"),
                     params.get("closure_leaves", ps.CLOSURE_LEAVES))
    best, _root, incumbent, stats = ps.search(
        width=params.get("width", 96), max_depth=params.get("max_depth", 200),
        max_battles=budget.limit, verbose=False, workers=1,
        max_seconds=budget.seconds_left())
    budget.used = stats.battles
    # **勝った台本の値だけを報告する**（規約2-3）。`best` は score の順で選ばれるので
    # 勝利とは限らない（`plan_search.py:600`）。勝てないまま終わると時間切れの節点が
    # `best` に残り、**実現していない決着AV**を報告することになる。
    # `incumbent` は勝利からしか更新されない（`plan_search.py:512`）ので、
    # 実際に達成した最良の決着AVはこちら。
    av = None if incumbent in (None, ps.INF) else incumbent
    script = None
    if (best is not None and getattr(best, "outcome", None) == "victory"
            and av is not None and abs(best.elapsed_av - av) < ps.EPS):
        script = tuple(best.script)
    # 第1項（地平での残HP）は、この算法が自分では持たない量である。
    # **撃破AVの最小化しか目的に持たない**ので、勝てないシナリオでは
    # 何を残すかを選んでいない。それでも同じ土俵に載せるため、返ってきた台本を
    # **1回だけ再生**して測る（`best` は勝利でなくても台本は持っている）。
    measured = best.script if best is not None else None
    final_hp, extra = _measure_final_hp(scenario, measured)
    return Outcome(best_av=av, battles=stats.battles + extra,
                   script=script if script is not None else
                   (tuple(measured) if measured is not None else None),
                   remaining_hp=final_hp,
                   meta={"score": params.get("score", "av"),
                         "best_outcome": getattr(best, "outcome", None),
                         "measure_battles": extra,
                         "stopped_by": stats.stopped_by})


def _run_fingerprint_beam(scenario, budget, params):
    """局面指紋ビーム。scoreA とは別算法として登録する。"""
    scenario.install()
    best, _root, incumbent, stats = fb.search(
        width=params.get("width", 96), max_depth=params.get("max_depth", 200),
        max_battles=budget.limit, verbose=False, workers=1,
        max_seconds=budget.seconds_left())
    budget.used = stats.battles
    av = None if incumbent in (None, ps.INF) else incumbent
    script = None
    if (best is not None and getattr(best, "outcome", None) == "victory"
            and av is not None and abs(best.elapsed_av - av) < ps.EPS):
        script = tuple(best.script)
    measured = best.script if best is not None else None
    final_hp, extra = _measure_final_hp(scenario, measured)
    return Outcome(
        best_av=av, battles=stats.battles + extra,
        script=script if script is not None else
        (tuple(measured) if measured is not None else None),
        remaining_hp=final_hp,
        meta={"algorithm": fb.ALGORITHM_NAME,
              "best_outcome": getattr(best, "outcome", None),
              "measure_battles": extra,
              "stopped_by": stats.stopped_by})


def _run_budget_search(scenario, budget, params):
    """
    予算固定の判定器。**予算 T は算法のパラメータ**として扱う。

    T を持つこと自体が算法の性質（判定型）なので、神託には当たらない。
    **`best_known_av` は使わない。** あれは 0.1 に丸められた測定結果で、
    T に転記すると敵の初回手番が刈られる（台帳冒頭「予算Tの持ち方」）。

    **T が決まっていないシナリオでは T = 地平**にする。そこは「300 内に倒せない」
    領域なので、問いは「いつまでに倒すか」から「300 の中でどれだけ削れるか」に
    変わる。`remaining_hp_at` は元から予算終端の残HPを最小化しているので、
    T を地平に置くだけでこの算法は**そのままダメージ最大化器**になる。
    """
    # **Board を先に作る。** 敵を据えてからでないと手番時刻を実測できない。
    board = bs.Board(spec=scenario.spec, max_time=scenario.max_time)
    target = params.get("budget") or scenario.budget() or scenario.max_time
    reqs = bs.parse_reqs(params.get("reqs", "hawk=2,ddd=1"))
    found, info, stats = bs.search(board, target, reqs,
                                   width=params.get("width", 96),
                                   max_depth=params.get("max_depth", 200),
                                   max_battles=budget.limit, verbose=False,
                                   key_mode=params.get("key", "fingerprint"),
                                   max_seconds=budget.seconds_left())
    budget.used = stats.battles
    if found is not None:
        return Outcome(best_av=info.elapsed_av, battles=stats.battles,
                       script=found, remaining_hp=0.0,
                       meta={"reached": True, "T": target})
    # `seen_best` は**勝敗を問わず** elapsed_av の最小を保持する
    # （`budget_search.py:558`）。敗北のAVは勝利より小さくなりうるので、
    # そのまま並べると勝利AVの列に敗北の数字が混ざる。**勝ったときだけ報告する**
    # （規約2-3）。既定の `flat_damage` では敗北が出ないため今は顕在化しないが、
    # 耐久寄りのシナリオを台帳に足すと効いてくる。
    best_av = info[1] if info and info[2] == "victory" else None
    # 第1項は探索中に控えてある（`Stats.best_final`）。**追加の戦闘は要らない。**
    final = stats.best_final
    return Outcome(best_av=best_av, battles=stats.battles,
                   script=final[0] if final else None,
                   remaining_hp=final[1] if final else None,
                   meta={"reached": False, "T": target,
                         "seen_outcome": info[2] if info else None,
                         "final_outcome": final[3] if final else None,
                         "stopped_by": stats.stopped_by})


def _run_iterative_widening(scenario, budget, params):
    """
    幅を倍々にしながら `budget_search` を繰り返す。**幅を事前に当てなくてよくなる。**

    幅は梃子ではない（否定リスト #10「効くのは幅ではなく破棄の可逆性」）。
    それでも運用上は厄介で、**足りないと全か無かで失敗する**:

        幅80 見つからず  →  幅88 到達 63.3     8 の差で結果が反転する

    途中で打ち切っても「惜しい答え」ではなく**何も出ない**ので、構成ごとに
    正しい幅を事前に知っている必要があった。構成を振るスイープでは、それが
    そのまま障害になる（`../_archive/solver_docs/HANDOFF_v34_reached.md` §3-1 が v35 の合格条件に据えた問題）。

    倍々に広げれば、当てる代わりに**時間が幅を決める**。各段は完結しているので
    いつ止めても答えがあり、等比なので総費用は最終段の 2 倍強で収まる。

    **各段は独立した探索**で、幅以外は同じ。段をまたいで状態は持ち越さない
    （持ち越すと「破棄の可逆性」を別の形で入れることになり、何が効いたのか
    切り分けられなくなる。それは `3`（chokudai）の主題）。
    """
    board = bs.Board(spec=scenario.spec, max_time=scenario.max_time)
    target = params.get("budget") or scenario.budget() or scenario.max_time
    reqs = bs.parse_reqs(params.get("reqs", "hawk=2,ddd=1"))
    key_mode = params.get("key", "fingerprint")
    max_depth = params.get("max_depth", 200)
    width = params.get("start_width", 8)
    max_width = params.get("max_width", 512)

    # **段をまたいだ重複を消す。** 広い段は狭い段の探索をほぼ丸ごと含むので、
    # 記憶化しないと同じ前置を何度も走らせる（実測 43%、最大5回）。
    # 編成・装備はこの器からは振っていないが、振るようになったら
    # `invalidate_eval_cache()` が要る（`budget_search` の該当節を読むこと）。
    if params.get("cache", True):
        bs.enable_eval_cache(True)
        bs.invalidate_eval_cache()

    best_hp = None          # 地平での残HP。小さいほど良い
    best_av = None          # 勝てたときの決着AV
    best_script = None
    passes = []             # (幅, 戦闘, 到達したか) の記録。効き方を読むために残す
    stopped_by = None
    evaluations = 0         # `evaluate` を呼んだ回数。戦闘数との差が記憶化で浮いた分

    try:
        while width <= max_width:
            left_battles = budget.left()
            left_seconds = budget.seconds_left()
            if left_battles <= 0:
                stopped_by = "battles"
                break
            if left_seconds is not None and left_seconds <= 0:
                stopped_by = "time"
                break

            found, info, stats = bs.search(board, target, reqs, width=width,
                                           max_depth=max_depth,
                                           max_battles=left_battles, verbose=False,
                                           key_mode=key_mode,
                                           max_seconds=left_seconds)
            budget.used += stats.battles
            evaluations += stats.evaluations
            passes.append((width, stats.battles, found is not None))

            if found is not None:
                # 受理は「T 以内に勝てる台本が1本あるか」なので、見つけた時点で答え。
                # 幅を広げてもこれより良い受理は無い（同じ T に対する判定だから）。
                return Outcome(best_av=info.elapsed_av, battles=budget.used,
                               script=found, remaining_hp=0.0,
                               meta={"reached": True, "T": target,
                                     "passes": passes, "width": width,
                                     "evaluations": evaluations,
                                     "saved_by_cache": evaluations - budget.used})

            final = stats.best_final
            if final is not None and (best_hp is None or final[1] < best_hp):
                best_hp, best_script = final[1], final[0]
            if info and info[2] == "victory" and (best_av is None or info[1] < best_av):
                best_av = info[1]

            if stats.stopped_by is not None:
                # 予算を使い切って打ち切られた段。次の段はもっと使うので回しても無駄。
                stopped_by = stats.stopped_by
                break
            width *= 2

        return Outcome(best_av=best_av, battles=budget.used, script=best_script,
                       remaining_hp=best_hp,
                       meta={"reached": False, "T": target, "passes": passes,
                             "stopped_by": stopped_by,
                             "evaluations": evaluations,
                             "saved_by_cache": evaluations - budget.used})
    finally:
        # **他の算法に漏らさない。** 記憶化は当てにしてよい前提（シナリオ・編成が固定）
        # が要るので、この算法の外では既定どおり無効に戻す。
        bs.enable_eval_cache(False)


def _run_chokudai(scenario, budget, params):
    """
    chokudai。深さごとのキューに残し、**捨てずに後回しにする**。

    幅というパラメータを持たないので、`budget_search` と違って
    「幅を当てる」問題が構造ごと無い。決めかねている3点
    （優先度・1巡の本数・組を使うか）は `params` で振れるようにしてあり、
    **どれが効くかは台帳で比べて決める**。
    """
    board = bs.Board(spec=scenario.spec, max_time=scenario.max_time)
    target = params.get("budget") or scenario.budget() or scenario.max_time
    reqs = bs.parse_reqs(params.get("reqs", "hawk=2,ddd=1"))
    # 巡回のたびに同じ前置を踏むことは無い（各節点は1度しか伸ばさない）ので、
    # 記憶化は反復幅拡大ほど効かない。それでも入れておくのは、
    # **同じ台帳で比べるときに条件を揃えるため**。
    if params.get("cache", True):
        bs.enable_eval_cache(True)
        bs.invalidate_eval_cache()
    try:
        found, info, stats = bs.chokudai(
            board, target, reqs,
            max_depth=params.get("max_depth", 200),
            max_battles=budget.limit, verbose=False,
            key_mode=params.get("key", "fingerprint"),
            max_seconds=budget.seconds_left(),
            per_depth=params.get("per_depth", 1),
            priority=params.get("priority", "score"),
            group=params.get("group", False),
            depth_window=params.get("depth_window"))
    finally:
        bs.enable_eval_cache(False)
    budget.used = stats.battles
    common = {"T": target, "evaluations": stats.evaluations,
              "stopped_by": stats.stopped_by,
              "per_depth": params.get("per_depth", 1),
              "priority": params.get("priority", "score"),
              "group": params.get("group", False),
              "depth_window": params.get("depth_window")}
    if found is not None:
        return Outcome(best_av=info.elapsed_av, battles=stats.battles,
                       script=found, remaining_hp=0.0,
                       meta={"reached": True, **common})
    best_av = info[1] if info and info[2] == "victory" else None
    final = stats.best_final
    return Outcome(best_av=best_av, battles=stats.battles,
                   script=final[0] if final else None,
                   remaining_hp=final[1] if final else None,
                   meta={"reached": False, **common})


def _run_solver(scenario, budget, params):
    """
    **T を教わらずに最良の台本を探す。** 判定器を繰り返し呼ぶ求解器。

    なぜ要るか
    ----------
    `budget_search` / `chokudai` は**判定器**である（「T 以内に倒せるか」に
    真偽で答える）。台帳ではその T を `best_known_av` から作っていたが、
    あれは**答えそのもの**で、`ALGORITHM_INTERFACE` §5-1 が禁じている
    「既知の最適解を参照する」を T という裏口から行っていたことになる。
    構成を振るスイープには既知最良が無いので、そのままでは使えない。

    どう外すか
    ----------
    **種は無料で手に入る。** 空の台本（キット既定）を1戦闘走らせれば、
    それ自体が完成した1本の台本なので決着AVが得られる（`ARCHITECTURE` §11）。
    そこを出発点にして T を締めていく。判定は T について単調なので、
    成功するたびに「もっと厳しい T」を問い直せる。

        T で判定 → 決着AV a で成功 → T を a より厳しくして再挑戦
                            失敗   → 直前の成功が答え

    **成功のたびに実際に再生できる台本が手に入る**ので、途中で打ち切っても
    常に答えがある（規約2-2）。下界 `L` は最初の味方の手番で、これも
    エンジンから実測するので神託にならない。

    締め方（`mode`）
    ----------------
    | 値 | 次の T | 性質 |
    |---|---|---|
    | `descend` | `a − 0.1` | 1段ずつ確実に良くなる。刻みが細かいと段数が増える |
    | `bisect` | `(L + a) / 2` | 段数は対数だが、失敗する判定を何度か踏む |

    失敗判定は木が枯れるまで回すので安くない（実測では「わずかに厳しすぎる T」で
    950戦闘、「正しい T」で1,394戦闘と同程度）。どちらが得かは測って決める。
    """
    board = bs.Board(spec=scenario.spec, max_time=scenario.max_time)
    reqs = bs.parse_reqs(params.get("reqs", "hawk=2,ddd=1"))
    mode = params.get("mode", "descend")
    inner = dict(params.get("inner", {}))
    lower = first_ally_turn()

    best_av = None
    best_script = None
    best_hp = None
    attempts = []           # (T, 結果, 戦闘) の記録。締め方の効き方を読むために残す

    if params.get("cache", True):
        bs.enable_eval_cache(True)
        bs.invalidate_eval_cache()
    try:
        # --- 種。キット既定を1戦闘だけ走らせる。**既知最良は読まない** ---
        before = bs.SIMULATIONS
        result, _plan = bs.evaluate(())
        budget.used += bs.SIMULATIONS - before
        capacity = bs.enemy_capacity()
        best_hp = bs.remaining_hp_at(result, scenario.max_time, capacity)
        if result.outcome == "victory":
            best_av = result.elapsed_av
            best_script = ()
        attempts.append(("種", result.elapsed_av, result.outcome, budget.used))

        if best_av is None:
            # キット既定が地平内に倒せない。**まず勝てる台本を1本見つける**ことに
            # 徹し、見つかったらそれを種にして通常の締めに入る。
            #
            # **ここで返してはいけない。** T=地平 では受理が `round(300,1)` なので、
            # **最初に偶然見つかった勝利がそのまま通る**。実測では `12M単体` が
            # 6戦闘・0秒で 186.6 を返していた（既知の最適 167.6 より 11% 悪い）。
            # 探索したのではなく、運で拾った1本を答えにしていた。
            found, info, stats = bs.chokudai(
                board, scenario.max_time, reqs, verbose=False,
                max_battles=budget.left(), max_seconds=budget.seconds_left(),
                key_mode=inner.get("key", "fingerprint"),
                per_depth=inner.get("per_depth", 16),
                depth_window=inner.get("depth_window", 4))
            budget.used += stats.battles
            attempts.append(("地平",
                             info.elapsed_av if found is not None else None,
                             "成功" if found is not None else
                             ("打切" if stats.stopped_by else "失敗"),
                             budget.used))
            if found is None:
                # 地平内に勝てる台本が無い。ここは**ダメージ最大化**の領域なので
                # T を締める意味が無い（`Outcome` の辞書式順位の第1項で比べる）。
                final = stats.best_final
                return Outcome(best_av=None, battles=budget.used,
                               script=final[0] if final else best_script,
                               remaining_hp=final[1] if final else best_hp,
                               meta={"mode": mode, "attempts": attempts,
                                     "L": lower, "damage_max": True})
            best_av = info.elapsed_av
            best_script = found
            best_hp = 0.0

        # --- T を締めていく ---
        # `jump` は成功後の跳び先。下界 L と達成値 a の間をどこまで下げるか。
        #   0.5 = 二分 / 小さいほど下界寄りに一気に締める
        jump = params.get("jump", 0.5)
        # `attempt_fraction` は**判定1回に渡す予算の上限**（残りに対する割合）。
        # これが無いと、1回の失敗が残り予算を全部食う。実測では到達が 2,089戦闘
        # なのに最後の失敗が 3,911戦闘を持っていき、総時間が3倍になった。
        # 失敗しても答えは保持されるので、打ち切って構わない。
        fraction = params.get("attempt_fraction", 1.0)
        while budget.left() > 0:
            if mode == "bisect":
                target = lower + (best_av - lower) * jump
            else:
                target = best_av - LOG_QUANTUM
            if target <= lower:
                break                   # 下界に届いた。これ以上は締められない

            cap = budget.left()
            if fraction < 1.0:
                cap = max(1, int(budget.left() * fraction))
            found, info, stats = bs.chokudai(
                board, target, reqs, verbose=False,
                max_battles=cap, max_seconds=budget.seconds_left(),
                key_mode=inner.get("key", "fingerprint"),
                per_depth=inner.get("per_depth", 16),
                depth_window=inner.get("depth_window", 4))
            budget.used += stats.battles
            # **「予算切れで失敗」と「木を尽くして失敗」は別物。** 前者は
            # 「その T では見つからなかった」としか言えず、不可能を意味しない。
            if found is not None:
                verdict = "成功"
            elif stats.stopped_by is not None:
                verdict = "打切"
            else:
                verdict = "失敗"
            attempts.append((round(target, 4),
                             info.elapsed_av if found is not None else None,
                             verdict, budget.used))

            if found is None:
                # **予算切れなら、そこで終える。** その予算で答えられなかった問いに、
                # より小さい予算を与えて近くを試しても何も分からない。
                # `attempt_fraction` を「残りの割合」にしたため判定の予算が
                # 2000→1000→500… と縮み、打切が8〜14回続いて予算を舐め尽くした
                # （無駄を減らすつもりが、無駄の形を変えただけだった）。
                if params.get("stop_on_cap", False) and stats.stopped_by is not None:
                    break
                if mode == "bisect":
                    # この T では無理だと分かった。下界をここまで押し上げる
                    lower = target
                    if best_av - lower <= LOG_QUANTUM:
                        break
                    continue
                break                   # descend は1段でも失敗したら終わり
            best_av = info.elapsed_av
            best_script = found
            best_hp = 0.0
            if stats.stopped_by is not None:
                break                   # 予算切れ。これ以上は回せない
    finally:
        bs.enable_eval_cache(False)

    return Outcome(best_av=best_av, battles=budget.used, script=best_script,
                   remaining_hp=best_hp,
                   meta={"mode": mode, "attempts": attempts, "L": lower})


# 名前 -> (包み, パラメータ, 説明)
# **同じ形で並ぶことだけが条件。** 中身は問わない。
ALGORITHMS = {
    "scoreA": (_run_plan_search, {"score": "av"},
               "撃破AV最小化ビーム（v22〜）"),
    "scoreB": (_run_plan_search, {"score": "burst"},
               "0行動値の閉包つき（v25〜）"),
    "beam/fingerprint": (_run_fingerprint_beam, {},
                         "撃破AVビーム。幅境界の同点群を局面指紋で散らす"),
    "budget/ep": (_run_budget_search, {"key": "ep"},
                  "予算固定・EP階級で散らす（v33）"),
    "budget/fingerprint": (_run_budget_search, {"key": "fingerprint"},
                           "予算固定・決定点の局面で散らす（v34）"),
    "budget/iterative": (_run_iterative_widening,
                         {"key": "fingerprint", "start_width": 8},
                         "反復幅拡大。**幅を事前に決めない**（v36）"),
    # chokudai の変種。**否定された行も消さない**（§3。再提案を防ぐ記録になる）。
    # v35 の測定: 素の chokudai は 4.5M×3 に到達できなかった（4変種とも 76.6 止まり）。
    # 原因は枝刈りの差ではなく**前線の凝集度**で、`window` がその軸を連続にする。
    "chokudai/1": (_run_chokudai, {"per_depth": 1},
                   "1巡で各深さ1本。**v35 で 4.5M×3 に未到達**"),
    "chokudai/4": (_run_chokudai, {"per_depth": 4},
                   "1巡で各深さ4本。**v35 で 4.5M×3 に未到達**"),
    "chokudai/4g": (_run_chokudai, {"per_depth": 4, "group": True},
                    "組を巡回して取る。削り合いでのみ最良、浅い決着では3倍悪化"),
    "chokudai/fifo": (_run_chokudai, {"per_depth": 4, "priority": "fifo"},
                      "**順位を付けない**対照。浅い決着では順位付きと同等だった"),
    # 窓つき。**ビームと chokudai の中間**を測る
    "chokudai/w1": (_run_chokudai, {"per_depth": 32, "depth_window": 1},
                    "最深1層だけを厚く。**ビームに最も近い**（ただし捨てない）"),
    "chokudai/w4": (_run_chokudai, {"per_depth": 16, "depth_window": 4},
                    "最深4層。凝集と可逆性の中間"),
    "chokudai/w8": (_run_chokudai, {"per_depth": 8, "depth_window": 8},
                    "最深8層。素の chokudai 寄り"),
    # 求解器。**T を教わらない**（既知最良を読まない）。中の判定器は w4 に固定し、
    # 締め方だけを振る（前回、窓と本数を同時に振って交絡させた反省）
    "solve/descend": (_run_solver, {"mode": "descend"},
                      "**T を自分で決める**。達成値から 0.1 ずつ締める"),
    "solve/bisect": (_run_solver, {"mode": "bisect"},
                     "**T を自分で決める**。下界と達成値を二分する"),
    # ここから下は1度に1つの軸だけ変えてある（交絡を避ける）
    "solve/bisect2": (_run_solver, {"mode": "bisect", "attempt_fraction": 0.5},
                      "二分＋**判定1回の予算を残りの半分まで**に制限"),
    "solve/dive": (_run_solver, {"mode": "bisect", "attempt_fraction": 0.5,
                                 "jump": 0.25},
                   "bisect2 から**跳び先を下界寄り**に。成功が安いことを利用"),
    "solve/dive2": (_run_solver, {"mode": "bisect", "attempt_fraction": 0.5,
                                  "jump": 0.25, "stop_on_cap": True},
                    "dive から**打切が出たら終える**。無駄な追試を止める"),
}


def register(name, runner, params=None, note=""):
    """
    算法を足す。**器を書き換えずに追加できること**が要件。

        bench.register("mine", my_runner, {"width": 64}, "説明")
    """
    ALGORITHMS[name] = (runner, dict(params or {}), note)


# ============================================================
# 実行
# ============================================================

def run_one(algorithm, scenario, battles, overrides=None, seconds=None):
    runner, params, _note = ALGORITHMS[algorithm]
    params = dict(params)
    params.update(overrides or {})
    budget = BattleBudget(battles, seconds=seconds)
    began = time.time()
    try:
        outcome = runner(scenario, budget, params)
    except BattleBudget.OutOfBattles:
        outcome = Outcome(battles=budget.used, meta={"打ち切り": True})
    except Exception as error:                      # 算法の失敗で表を落とさない
        outcome = Outcome(battles=budget.used, meta={"error": repr(error)})
    outcome.meta["seconds"] = round(time.time() - began, 1)
    return outcome


def cell_text(out, scenario):
    """
    1セルの表示。**倒せた行と倒せない行で読む量が変わる**ので、そこを明示する。

        63.3 AV / 1567戦闘        地平内に決着。第2項で比べている
        残18%(5.4M) / 3000戦闘    決着せず。第1項（出せたダメージ）で比べている
    """
    if out is None or out.meta.get("skipped"):
        return "—"
    if out.meta.get("error"):
        return "失敗"
    if out.best_av is not None:
        return f"{out.best_av} AV / {out.battles}戦闘"
    if out.remaining_hp is None:
        return f"測れず / {out.battles}戦闘"
    total = scenario.total_hp()
    frac = out.remaining_hp / total if total else 0.0
    return f"残{frac:.0%}({out.remaining_hp/1e6:.2f}M) / {out.battles}戦闘"


def table(results, algorithms, scenarios):
    """**勝敗が入れ替わる行を探すための表。** 平均は出さない。"""
    width = max(20, *(len(a) for a in algorithms)) + 4
    print("シナリオ".ljust(16) + "".join(a.ljust(width) for a in algorithms))
    flipped = []
    for scenario in scenarios:
        cells = [cell_text(results.get((scenario.name, name)), scenario)
                 for name in algorithms]
        print(scenario.name.ljust(16) + "".join(c.ljust(width) for c in cells))
        # 差の判定は**辞書式の順位**で行う。決着AVだけを見ると、倒せない行が
        # 全て None になって「差が無い」と誤読する。
        keys = [results[(scenario.name, n)].rank_key() for n in algorithms
                if (scenario.name, n) in results
                and not results[(scenario.name, n)].meta.get("skipped")
                and not results[(scenario.name, n)].meta.get("error")]
        if keys and min(keys) != max(keys):
            flipped.append(scenario.name)
    print()
    print("順位は辞書式 (地平での残HP, 決着AV)。倒せた行は AV、倒せない行は残HPで比べる")
    if flipped:
        print(f"**差が出たシナリオ**: {', '.join(flipped)}")
        print("  → どの構造で差が出るかを切り分けること。平均を取らない")
    else:
        print("この台帳の範囲では差が出なかった（**証明ではない**）")


def main():
    parser = argparse.ArgumentParser(description="探索アルゴリズムの統一評価")
    parser.add_argument("--battles", type=int, default=3000,
                        help="戦闘数の上限。**これを固定して最良AVを比べる**")
    parser.add_argument("--seconds", type=float, default=None,
                        help="1セルの壁時計での上限。**戦闘数の上限と併用**する。"
                             "既定は無効。有効にすると結果が機械に依存するので、"
                             "算法どうしの比較ではなくスイープの時間予算に使う")
    parser.add_argument("--width", type=int, default=None)
    parser.add_argument("--algos", default=None, help="カンマ区切り。既定は全部")
    parser.add_argument("--scenarios", default=None, help="カンマ区切り")
    parser.add_argument("--held-out", action="store_true",
                        help="保留組も回す。**調整中は使わないこと**")
    parser.add_argument("--smoke", action="store_true",
                        help="全算法が動くかだけ見る（戦闘上限を小さくする）")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--find-t", action="store_true",
                        help="台帳の既知最良AVを測る。**一度だけ回して台帳に書く**")
    args = parser.parse_args()

    if args.find_t:
        names = ([n.strip() for n in args.scenarios.split(",")]
                 if args.scenarios else [s.name for s in SCENARIOS])
        print("既知最良AVの測定（scoreA / scoreB のうち良い方）")
        print("**最適性の証明ではない。** より良い解が出たら台帳を更新すること")
        for name in names:
            scenario = BY_NAME[name]
            best = None
            for algo in ("scoreA", "scoreB"):
                out = run_one(algo, scenario, args.battles,
                              {"width": args.width or 128})
                if out.best_av is not None and (best is None or out.best_av < best):
                    best = out.best_av
                print(f"  {name:<14} {algo:<8} 最良AV={out.best_av}  "
                      f"戦闘{out.battles}  {out.meta.get('seconds')}秒")
            old = scenario.best_known_av
            mark = "" if old is None else f"  （台帳 {old}）"
            print(f"  {name:<14} → 既知最良 {best}{mark}")
        return

    if args.list:
        print("算法")
        for name, (_r, params, note) in ALGORITHMS.items():
            print(f"  {name:<22} {note}   {params}")
        print("\nシナリオ")
        for s in SCENARIOS:
            tag = " [保留組]" if s.held_out else ""
            known = f"既知最良={s.best_known_av}" if s.best_known_av else "既知最良=未測定"
            s.install()                       # 手番時刻の実測に敵が要る
            budget = f"T={s.budget():.6f}" if s.budget() else "T=地平（ダメージ最大化）"
            print(f"  {s.name:<14}{tag:<10} {s.shape():<24} "
                  f"合計{s.total_hp()/1e6:g}M  max_time={s.max_time:g}  {budget}  {known}")
            print(f"      {s.note}")
        return

    names = ([n.strip() for n in args.algos.split(",")] if args.algos
             else list(ALGORITHMS))
    if args.scenarios:
        chosen = [BY_NAME[n.strip()] for n in args.scenarios.split(",")]
    else:
        chosen = [s for s in SCENARIOS if args.held_out or not s.held_out]

    battles = 60 if args.smoke else args.battles
    overrides = {"width": args.width} if args.width else {}
    if args.smoke:
        overrides["width"] = overrides.get("width", 8)

    print("=" * 78)
    print(f"戦闘上限={battles}  算法={len(names)}  シナリオ={len(chosen)}"
          + (f"  時間上限={args.seconds}秒/セル" if args.seconds else "")
          + ("   （煙試験）" if args.smoke else ""))
    print("**既知最良は最適性の証明ではない。** より良い解が出たら台帳を更新すること")
    if args.seconds:
        print("**時間で切ると結果が機械に依存する。** 算法どうしの比較は戦闘数で行うこと")
    print()

    results = {}
    for scenario in chosen:
        print(f"{scenario.name}  {scenario.shape()}  合計{scenario.total_hp()/1e6:g}M"
              + ("  [保留組]" if scenario.held_out else ""))
        for name in names:
            out = run_one(name, scenario, battles, overrides, seconds=args.seconds)
            results[(scenario.name, name)] = out
            note = out.meta.get("error") or out.meta.get("skipped") or ""
            if out.meta.get("stopped_by") == "time":
                note = f"時間で打ち切り  {note}"
            print(f"    {name:<22} {cell_text(out, scenario):<26}"
                  f"{out.meta.get('seconds')}秒  {note}")
        print()

    print("=" * 78)
    table(results, names, chosen)


if __name__ == "__main__":
    main()
