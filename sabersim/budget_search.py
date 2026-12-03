"""
予算固定の探索 — 「行動値 T までに倒せるか」を、木探索を避けて解く。

`plan_search.py` との違い
--------------------------
`plan_search` は撃破AVを最小化する。枝刈りは「経過AV >= 暫定解」で、
**過去に使ったコスト**だけを見る。未来を予測しないので、予算を超える
その瞬間まで深く掘り続ける（`ARCHITECTURE.md` §11）。

ここでは目的を「予算 T での実行可能性」に変える。すると常に
**残り時間 Δt = T − t** が分かるので、「どんなに都合よく事が運んでも
物理的に獲得できない」ことを O(1) で示して、掘る前に刈れる。

    フィルターを通った枝   実際にシミュレーションを進める
    引っかかった枝         木探索せずに捨てる

これは A* の許容的ヒューリスティック h(n) と同じ立場にある。
**「厳密に満たせるかの証明」ではなく「絶対に無理だという証明」**なので、
上に倒し損ねた瞬間に最適解を切る。だから `--verify` を必ず先に通すこと。

2種類のフィルター（許容性の根拠が違う）
----------------------------------------
**`time`（無条件に許容的）**
    経過AVは単調非減少なので、`t > T` なら以後どうやっても T に収まらない。
    これは仮定を一切置かない。

**`resource`（仮説つき）**
    「T に勝つには 鷹×h と ダンス×d が要る」という要件と、残り時間から
    逆算した最大獲得資源を突き合わせる。要件は `exp25_av_points` の格子から
    得るが、**「勝ち方はこの形しかない」ことは証明していない**。
    したがってこれは仮説の検証に使うものであって、
    無条件の最適性保証は与えない。`--filter time` で外せる。

E6 を忘れないこと
-----------------
セイバーの必殺技に必要なEPを `360 × 回数` と書くと**最適解を切る**。
E6 は初回と以降3回ごとに 300 を返すので、実効コストはずっと安い。
実測で、既知の 63.3 の解は 4 EP の差でこの誤りに引っかかった。

    必要EP = 最大EP × 回数 − E6回復 × ((回数 + 2) // 3)

同じ理由で、セイバーの手番数を自然な周期だけで数えてもいけない
（`10000/119.62 = 83.6 AV`。即行動を勘定しないと 63 AV までに 0 回になる）。

    python3 budget_search.py --verify
    python3 budget_search.py --budget 63.2911 --reqs hawk=2,ddd=1
    python3 budget_search.py --sweep --width 64
"""

import argparse
import ast
import heapq
import math
import os
import re
import time

from core.entities import AP_THRESHOLD, buff_stacks
from core.policies import Plan
from core.simulation import run_simulation
from characters.plan_options import action_options
import characters.saber_kit as saber_kit
import plan_search as ps
from exp24_av_lattice import measure_start, measure_energy, gear_advances

EPS = 1e-6


# ============================================================
# 盤面の定数（全部エンジンから実測する。手で書かない）
# ============================================================

class Board:
    """
    フィルターが使う定数を1か所に集める。

    **装備・パーティを振ると全部変わる**ので、直書きしてはいけない。
    目的は構成の最適化なので、構成ごとに測り直せることが要る。
    """

    def __init__(self, hp=None, count=None, spec=None, max_time=None):
        ps.install_scenario(hp, count, spec, max_time)
        self.start = measure_start()
        self.energy = measure_energy()
        self.hawk_pct, self.ddd_pct = gear_advances()
        self.names = list(self.start["ally_names"])
        self.spd = list(self.start["spd_on"])          # 速い側＝上に倒す
        self.enemy_spd = list(self.start["enemy_spd"])
        self.saber = self.names.index("Saber") if "Saber" in self.names else -1
        self.tribbie = self.names.index("Tribbie") if "Tribbie" in self.names else -1
        self.e6 = float(self.energy["saber_e6_ep"])
        self.core_ep = float(saber_kit.CORE_EP_VALUE)

    def index(self, name):
        return self.names.index(name) if name in self.names else -1


# ============================================================
# 観測プラン — 台本を使い切った瞬間の状態を軽く控える
# ============================================================

# ============================================================
# 決定点の局面の指紋（v34）
# ============================================================

# 分岐で変わらないもの。含めても分解能は増えず、走査が重くなるだけ。
STATIC_FIELDS = frozenset({
    "kit", "effect_sources", "action_policy", "ultimate_trigger_policy",
    "ultimate_order_policy", "stat_sources", "energy_gain", "stats",
    "element", "path", "level", "eidolon", "use_technique", "max_energy",
    "weaknesses", "res", "max_toughness", "flat_damage", "max_hp",
    "base_aggro", "sp_max", "sp_min",
})


def _fold(obj, seen):
    """局面を比較可能な値に畳む。循環（バフ → 所有者 → バフ）は名前に潰す。"""
    if isinstance(obj, bool) or obj is None:
        return obj
    if isinstance(obj, float):
        return round(obj, 6)
    if isinstance(obj, (int, str)):
        return obj
    if isinstance(obj, (list, tuple)):
        return tuple(_fold(x, seen) for x in obj)
    if isinstance(obj, (set, frozenset)):
        return tuple(sorted(str(x) for x in obj))
    if isinstance(obj, dict):
        return tuple(sorted((str(k), _fold(v, seen))
                            for k, v in obj.items() if k not in STATIC_FIELDS))
    if callable(obj):
        return None
    body = getattr(obj, "__dict__", None)
    if body is None:
        return repr(obj)
    if id(obj) in seen:
        return ("ref", getattr(obj, "name", type(obj).__name__))
    seen = seen | {id(obj)}
    return tuple(sorted((k, _fold(v, seen))
                        for k, v in body.items() if k not in STATIC_FIELDS))


def state_fingerprint(ctx):
    """
    決定点の局面。味方・敵・SP・時刻を**再帰的に辿って**畳んだもの。

    **手でフィールドを並べないこと。** 手で並べたときは `buffs[].duration` や
    `countdowns[0].owner.energy` を落とした前例がある。局面を辿れば、
    キャラや効果を足しても書き忘れが起きない。
    """
    party = ctx.party
    return (round(float(ctx.current_time), 6),
            getattr(party, "shared_sp", None),
            _fold(list(party.members), set()),
            _fold(list(ctx.enemies), set()))


class ProbePlan(Plan):
    """
    台本を使い切った最初の決定点で、フィルターに要る値だけを控える。

    `analysis.closure.SnapPlan` は `copy.deepcopy(ctx)` を取るが、
    フィルターに要るのは数個のスカラーだけなので、そこまでの費用は要らない
    （deepcopy は v26 で「Score B が壁時計で負ける」原因になっている）。

    控える時点は**子が枝分かれする決定点そのもの**。したがって親を1回
    走らせれば、その子全部をまとめて判定できる（`plan_search` の
    「親の部分木ごと刈る」と同じ粒度）。
    """

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.probe = None
        self.fingerprint = None

    def _capture(self, ctx):
        if self.probe is not None or ctx is None:
            return
        if len(self.trace) < len(self.script):
            return
        party = ctx.party
        # 局面の指紋。**尾が走る前のここで取る**（v34 検証3(c)）
        self.fingerprint = state_fingerprint(ctx)
        self.probe = {
            # **属性名は `current_time`。** `elapsed` は存在しないので
            # getattr の既定値 0.0 に落ち、残り時間が常に満額になる（実際になった）。
            "elapsed": float(ctx.current_time),
            "energy": [float(m.energy) for m in party.members],
            "max_energy": [float(m.max_energy) for m in party.members],
            "core": [buff_stacks(m, saber_kit.CORE_SOURCE) for m in party.members],
            # **現在のAPを控える。** これが無いと手番数を AP=0 から数えることになり、
            # `ceil` で全員に1手番を与える羽目になって上限が常に膨らむ
            # （実測でフィルターが一度も発火しなかった原因）。
            "ap": [float(m.action_point) for m in party.members],
            "alive": [bool(m.alive) for m in party.members],
            "enemies_alive": sum(1 for e in ctx.enemies if e.alive),
        }

    def action_policy(self, actor, party, ctx=None):
        self._capture(ctx)
        return super().action_policy(actor, party, ctx)

    def ultimate_order_policy(self, candidates, ctx):
        self._capture(ctx)
        return super().ultimate_order_policy(candidates, ctx)


# ============================================================
# フィルター h(n) — O(1)。「絶対に無理」だけを示す
# ============================================================

def max_turns_in(av, spd, ap=0.0, extra=0):
    """
    残り `av` の間に取りうる手番数の**上限**。

    現在のAPから数える。前倒しと即行動は AP を飛ばすので `extra` で足す。

    **`ceil` で誤魔化さないこと。** AP を 0 から数えて切り上げると、
    残りがわずかでも全員に1手番を与えることになり、上限が常に膨らんで
    フィルターが一度も発火しなくなる（実測でそうなった）。
    一方、前倒しと即行動を無視すると今度は上限が足りず、最適解を切る。
    **どちらの誤りも `extra` を正しく見積もることでしか避けられない。**
    """
    if av < 0:
        return 0
    return int((av * spd + ap) / AP_THRESHOLD) + int(extra)


def max_ultimates_in(board, probe, remaining):
    """
    残り時間に味方が撃てる必殺技の回数の**上限**（粗く、多い側に）。

    自然な手番数 + 1（既に満タンの分）を全員ぶん足す。EPの検査はしないので
    実際よりずっと多い。ここを厳しくするとEPの循環に入るので、粗いままにする。
    """
    n = 0
    for i in range(len(board.names)):
        if probe["alive"][i]:
            n += max_turns_in(remaining, board.spd[i], probe["ap"][i]) + 1
    return n


def max_extra_turns(board, probe, unit, remaining):
    """
    前倒しと即行動によって、そのユニットの手番が増えうる数の**上限**。

    **1回の必殺で乗る前倒しは高々 4900**（鷹2500 + ダンス2400。両方同時に
    乗るのはトリビーの必殺のときだけなので、これでも十分に甘い）。
    1手番ぶん 10000 を作るには **3回以上**要る。

    ここを「必殺回数ぶんだけ手番が増える」と書くと上限が数倍に膨れ、
    フィルターが一度も発火しなくなる（実測でそうなった）。
    即行動はセイバーだけで、1回の必殺につき高々1回。
    """
    ults = max_ultimates_in(board, probe, remaining)
    extra = int(ults * (AP_THRESHOLD * (board.hawk_pct or 0.0)
                        + AP_THRESHOLD * (board.ddd_pct or 0.0)) // AP_THRESHOLD)
    if unit == board.saber:
        extra += ults                      # 即行動はセイバー専用
    return extra


def needed_energy(board, unit, count):
    """
    その者が `count` 回の必殺技を撃つのに要るEPの**下限**。

    **E6 を引くこと。** セイバーは初回と以降3回ごとに 300 を返すので、
    `最大EP × 回数` と書くと過大になり、最適解を切る。
    """
    need = board.energy["max_ep"][unit] * count
    if unit == board.saber and board.e6:
        need -= board.e6 * ((count + 2) // 3)
    return max(0.0, need)


def max_future_energy(board, probe, unit, remaining):
    """
    残り `remaining` の間にその者が得られるEPの**上限**。

    全部「最も都合よく運んだ場合」で数える。上に倒し損ねると
    最適解を切るので、迷ったら多い側に取る。
    """
    e = board.energy
    total = 0.0

    # 自分の手番。スキル(+30)に加えて炉心が乗る者はその分も。
    turns = max_turns_in(remaining, board.spd[unit], probe["ap"][unit],
                         max_extra_turns(board, probe, unit, remaining))
    total += turns * e["per_turn"][unit]
    if unit == board.saber:
        total += turns * board.core_ep * 3          # 通常スキルで炉心+3

    # 味方の必殺技。全員が残り時間いっぱい撃てたと仮定する。
    ally_ults = 0
    huohuo_ults = 0
    for i in range(len(board.names)):
        if not probe["alive"][i]:
            continue
        n = max_turns_in(remaining, board.spd[i], probe["ap"][i],
                         max_extra_turns(board, probe, i, remaining)) + 1
        ally_ults += n
        if board.names[i] == "Huohuo":
            huohuo_ults = n
    if unit == board.saber:
        total += ally_ults * e["core_per_ult"]      # 炉心共鳴（誰の必殺でも溜まる）
    # **配布元を取り違えないこと。** 味方全体にEPを配るのはフォフォの必殺だけ。
    # 全員の必殺回数に掛けると上限が数倍に膨れ、フィルターが一度も発火しなくなる。
    total += e["max_ep"][unit] * e["huohuo_pct"] * huohuo_ults

    # 被弾。敵が全員最速で動き、全部当たったとする（被弾EPは全員に入る）。
    hits = sum(max_turns_in(remaining, s, AP_THRESHOLD - 1e-9)
               for s in board.enemy_spd)   # 敵のAPは観測していないので満タン扱い
    total += hits * e["per_hit"][unit]

    # 撃破ボーナス。残っている敵を全部倒せたとする。
    total += e["defeat_ep"] * probe["enemies_alive"]
    return total


def can_potentially_reach(board, probe, budget, reqs, detail=None):
    """
    この局面から予算 `budget` 内に `reqs` を満たせる**可能性**があるか。

    False は「物理的に絶対に無理」を意味する。True は何も保証しない
    （甘く見積もっているので、通っても実際には届かないことがある）。

    `detail` に辞書を渡すと、判定の内訳が入る。**合計だけを見ていると
    項目の欠落に気づけない**（E6 と即行動の欠落が実際にそうだった）ので、
    検査はこの内訳を突き合わせる。
    """
    remaining = budget - probe["elapsed"]
    if remaining < -EPS:
        if detail is not None:
            detail["reason"] = "予算超過"
        return False

    for key, unit_name in (("hawk", "Saber"), ("ddd", "Tribbie")):
        count = int(reqs.get(key, 0))
        if count <= 0:
            continue
        unit = board.index(unit_name)
        if unit < 0 or not probe["alive"][unit]:
            if detail is not None:
                detail["reason"] = f"{unit_name} が不在または戦闘不能"
            return False

        have = probe["energy"][unit]
        if unit == board.saber:
            have += probe["core"][unit] * board.core_ep      # 炉心は EP 換算で持てる
        future = max_future_energy(board, probe, unit, remaining)
        need = needed_energy(board, unit, count)
        if detail is not None:
            detail[unit_name] = {"現在": have, "未来の上限": future,
                                 "必要": need, "残り": remaining}
        if have + future < need - EPS:
            if detail is not None:
                detail["reason"] = f"{unit_name} のEPが届かない"
            return False
    return True


# ============================================================
# 探索
# ============================================================

class Stats:
    def __init__(self):
        self.battles = 0          # **実際に走らせた**戦闘。記憶化のヒットは含まない
        self.evaluations = 0      # `evaluate` を呼んだ回数。差が記憶化で浮いた分
        self.pruned_time = 0
        self.pruned_resource = 0
        self.dropped = 0
        self.truncated = False
        # 何で打ち切ったか。None / "battles" / "time"。報告にだけ使う
        self.stopped_by = None
        self.seconds = 0.0
        # 地平（`ps.MAX_TIME`）での戦果が最も良かった台本。
        # `(台本, 残HP, 決着AV, 決着の種類)`。**探索には一切使わない**（観測専用）。
        self.best_final = None


_EXTRA_RE = re.compile(r"^(?P<target>[^:]+):(?P<amount>-?[\d.]+)\(")


def remaining_hp_at(result, budget, capacity):
    """
    予算の終端における敵の残HPの合計。**順位付けに使う。小さいほど良い。**

    **超過ダメージを数えない**（敵ごとに最大HPで頭打ちにする）。ここが要点で、
    素朴に「与えたダメージの合計」で順位を付けると、削り切った先まで数えるので
    順位が過剰damageで作られる。実測では既知の最適解の前置16手で指標が
    3.6分の1に落ち、**最適解が捨てられていた**。

    さらに重要なのは、**保留（`ultimate_order` で None を選ぶ）が減点されない**こと。
    63.3 の解は敵の手番 63.2911 の直前まで7回保留してから2回撃つので、
    「今どれだけ出したか」で測ると保留のたびに沈む。残HPなら保持は中立。
    これは `ARCHITECTURE.md` §11 が Score A について書いている病理と同じ形で、
    指標を「進行」から「終端の状態」に移すことで避けている。
    """
    # **ログの `elapsed_av` は小数1桁に丸められている**（`core/context.py:184`）。
    # 予算 63.2911 の決着は `63.3` と書かれるので、生の値と比べると
    # **決着の行が丸ごと除外される**（実測で残HPが 12M に張り付いた）。
    # 丸めの粒度に合わせて比較する。
    limit = round(budget, 1) + 1e-9
    dealt = {}
    for row in result.rows or []:
        try:
            if float(row.get("elapsed_av") or 0.0) > limit:
                continue
        except (TypeError, ValueError):
            continue
        targets = [t.strip() for t in str(row.get("target") or "").split(",") if t.strip()]
        amounts = [a.strip() for a in str(row.get("damage") or "").split(",") if a.strip()]
        for name, amount in zip(targets, amounts):
            try:
                dealt[name] = dealt.get(name, 0.0) + float(amount)
            except ValueError:
                pass
        for token in str(row.get("extra_damage") or "").split(","):
            m = _EXTRA_RE.match(token.strip())
            if m:
                name = m.group("target")
                dealt[name] = dealt.get(name, 0.0) + float(m.group("amount"))
    left = 0.0
    for name, cap in capacity.items():
        left += max(0.0, cap - min(dealt.get(name, 0.0), cap))
    return left


def energy_band(value, maximum):
    """
    EPを階級に落とす。**上に細かく、下に粗く。**

    EPは線形に効かない。効くのは「いま撃てるか」の一点で、50%と60%の差は
    ほとんど意味を持たない。等間隔に切ると、意味の無いところに刻みを使って
    意味のあるところを潰すことになる。
    """
    ratio = (value / maximum) if maximum else 0.0
    if ratio >= 1.0:
        return 3           # 撃てる
    if ratio >= 0.75:
        return 2
    if ratio >= 0.5:
        return 1
    return 0


def diversity_key(board, probe):
    """
    枝を散らすための組分け。**切るためではなく、選び方を均すために使う。**

    残HPだけで並べると、深さ12で186個の子が8段階に潰れ、同点内は
    台本の辞書順という探索と無関係な基準で幅を占有される（実測でそうなった）。
    EPの階級を足すと 19〜22 組に分かれ、**既知の最適解は深さ11以降
    単独の組に立つ**。組から均等に取れば必ず選ばれる。

    **同一視には使わない。** 階級化した状態をまとめて捨てるのは
    否定リスト #8（同時刻＝等価とみなす縮約、一致率10%で否定）と同じ失敗を招く。
    ここでは1つも捨てず、順番を変えるだけなので、最適解を落とす risk は増えない。
    """
    if probe is None:
        return ()
    bands = tuple(energy_band(probe["energy"][i], probe["max_energy"][i])
                  for i in range(len(probe["energy"])))
    core = min(probe["core"][board.saber], 7) // 3 if board.saber >= 0 else 0
    return (bands, core)


def group_key(board, plan, mode="fingerprint"):
    """
    枝を散らすための組。`ep` が v33 の EP階級、`fingerprint` が決定点の局面。

    **EP階級は粗すぎた。** v34 検証3(c) で、深さ9の同じ組の24枝が、局面では
    14通りに割れていることが分かった。EP階級で見ると同値なので同じ組に押し込まれ、
    幅を奪い合っていた。局面で分けると深さ9で 13組 → 77組 になり、
    既知の最適解は単独の組に立つ。

    予算終端の残HPも同じ盲点を持つ（評価が「前置＋キット既定で最後まで」なので、
    キット既定の尾が前置の違いを均す）。**組だけが決定点を読んでいる。**
    """
    if mode == "ep":
        return diversity_key(board, plan.probe)
    fingerprint = getattr(plan, "fingerprint", None)
    return fingerprint if fingerprint is not None else ()


def spread(children, width):
    """
    組を巡回しながら1つずつ取る。組内は評価の良い順。

    上位を単純に切ると、差の付かない局面で1つの組が幅を占有する。
    巡回して取ることで、どの組も最低1つは残る。
    """
    if width <= 0 or len(children) <= width:
        return [c[2] for c in sorted(children, key=lambda c: c[0])]
    groups = {}
    for score, key, script in sorted(children, key=lambda c: c[0]):
        groups.setdefault(key, []).append(script)
    picked = []
    order = sorted(groups, key=lambda k: groups[k][0] if False else 0)
    while len(picked) < width:
        moved = False
        for key in list(groups):
            bucket = groups[key]
            if bucket:
                picked.append(bucket.pop(0))
                moved = True
                if len(picked) >= width:
                    break
        if not moved:
            break
    return picked


def enemy_capacity():
    """敵ごとの最大HP。順位付けで超過を切り捨てるために要る。"""
    waves = ps.build_enemies()
    flat = [e for w in waves for e in w] if waves and isinstance(waves[0], list) else list(waves)
    return {e.name: float(e.max_hp) for e in flat}


# ============================================================
# 評価の記憶化
#
# `evaluate(script)` は台本だけで決まる**純関数**である（同じ入力で同じログ＝
# 不変条件8。会心も `CRIT_EXPECTED` で乱数に依らない）。したがって同じ台本を
# 二度走らせるのは、答えが分かっているものを計算し直しているだけ。
#
# 反復幅拡大がこれを大量に踏む。`spread` は同じ入力に対して幅に単調（幅2Wで取る
# 最初のW個は幅Wと一致）なので、広い段は狭い段の探索をほぼ丸ごと含む。
# 実測では `4.5M×3` で 4,690回の評価のうち **2,031回（43%）が重複**しており、
# 同じ前置が最大5回走っていた。
#
# **これは否定リスト #2（状態の合流／動的計画法）とは別物。** あちらは
# 「異なる前置が同じ局面に達するのを合流させる」話で、指紋に何を入れるかという
# 難しさがある。こちらは**同一の前置を2度計算しない**だけなので、探索の意味論を
# 一切変えない。`plan_search` にも同種の再利用が既にある（同 py:563）。
#
# **無効化を誤ると静かに壊れる。** `evaluate` が純関数なのは
# 「シナリオ・編成・装備・設定が固定」という前提の下でだけである。
# シナリオはキーに含めて自動で無効化するが、**編成・装備を振ったときは
# `invalidate_eval_cache()` を呼ぶこと**（そこは器の側からは見えない）。
# ============================================================

EVAL_CACHE_ON = False       # 既定は無効。使う側が明示的に入れる
_EVAL_CACHE = {}
_CACHE_GENERATION = 0
SIMULATIONS = 0             # 実際に走らせた戦闘の総数。**記憶化のヒットは含まない**


def enable_eval_cache(on=True):
    """記憶化を入れる／外す。切り替えるときは中身も捨てる。"""
    global EVAL_CACHE_ON
    EVAL_CACHE_ON = bool(on)
    _EVAL_CACHE.clear()


def invalidate_eval_cache():
    """
    記憶を全部捨てる。**編成・装備・設定を変えたら必ず呼ぶこと。**

    シナリオ（HP・ウェーブ・地平）はキーに入っているので自動で無効化されるが、
    `ps.build_party` が返すものが変わったことはキーからは分からない。
    """
    global _CACHE_GENERATION
    _CACHE_GENERATION += 1
    _EVAL_CACHE.clear()


def eval_cache_info():
    """記憶の状態。報告用。"""
    return {"on": EVAL_CACHE_ON, "entries": len(_EVAL_CACHE),
            "simulations": SIMULATIONS}


def _cache_token():
    """`evaluate` の結果を変えるもののうち、キーに入れられるもの。"""
    return (ps.SCENARIO_HP, ps.SCENARIO_COUNT, ps.SCENARIO_SPEC,
            ps.MAX_TIME, _CACHE_GENERATION)


def _evaluate_once(script):
    """台本を1本**実際に**走らせる。ここだけが戦闘を消費する。"""
    global SIMULATIONS
    SIMULATIONS += 1
    party = ps.build_party()
    plan = ProbePlan(tuple(script), options_fn=action_options)
    plan.attach(party)
    result = run_simulation(party, ps.build_enemies(),
                            max_time=ps.MAX_TIME, settings=ps.SETTINGS)
    return result, plan


def evaluate(script):
    """台本を1本走らせ、`(結果, 観測)` を返す。記憶化が入っていれば使い回す。"""
    key = tuple(script)
    if not EVAL_CACHE_ON:
        return _evaluate_once(key)
    full_key = (_cache_token(), key)
    hit = _EVAL_CACHE.get(full_key)
    if hit is not None:
        return hit
    out = _evaluate_once(key)
    _EVAL_CACHE[full_key] = out
    return out


def search(board, budget, reqs, width=0, max_depth=200, max_battles=200_000,
           use_filter=("time", "resource"), verbose=True,
           key_mode="fingerprint", max_seconds=None):
    """
    予算 `budget` 内に勝てる台本があるかを探す。

    見つけたら**そこで打ち切る**（実行可能性なので1本あれば十分）。
    尽くしても見つからなければ「不可能」。フィルターが許容的である限り、
    切った枝に解は無いので、この結論は保たれる。

    `max_seconds` は壁時計での打ち切り。**既定は None（無効）。**
    有効にすると同じ入力でも機械の速さや負荷で結果が変わるので、
    不変条件8「回帰は決定的」が成り立たなくなる。スイープのように
    「時間を予算にしたい」用途だけで使い、比較の指標は戦闘数のままにすること
    （壁時計は実装言語や並列度で動くが戦闘数は動かない。v26 の作法）。
    """
    stats = Stats()
    began = time.time()
    capacity = enemy_capacity()
    frontier = [()]
    seen_best = None
    # **受理は丸めの粒度で行う。** `BattleResult.elapsed_av` は
    # `core/simulation.py:187` で小数1桁に丸められている。生の予算 63.2911 と
    # 比べると 63.3 の決着が `63.3 > 63.2911` で弾かれ、**既知の最適解を
    # そのまま並べても「見つからず」と答える**（v33 で実際にそうなっていた。
    # 幅160 の実行が `最良 victory 63.3` を持ちながら不到達を報告した）。
    # 同じ丸めの罠を順位付け・比較・受理で3度踏んでいる。
    accept_limit = round(budget, 1) + EPS

    for depth in range(max_depth):
        children = []
        for prefix in frontier:
            if stats.battles >= max_battles:
                stats.truncated = True
                stats.stopped_by = "battles"
                break
            # 時間の門は**戦闘の直前**に置く。1戦闘は 30〜120ms なので、
            # ここで見れば超過はその1回ぶんに収まる。
            if max_seconds is not None and time.time() - began >= max_seconds:
                stats.truncated = True
                stats.stopped_by = "time"
                break
            # **記憶化のヒットは戦闘を消費していない**ので数えない。
            # 台帳の指標は戦闘数なので、ここを素朴に +1 にすると
            # 記憶化の効果が数字に出ないまま費用だけ計上されることになる。
            before = SIMULATIONS
            result, plan = evaluate(prefix)
            stats.battles += SIMULATIONS - before
            stats.evaluations += 1

            # **目的関数の第1項**を控える。予算 `budget` は「いつまでに倒すか」を
            # 問う算法側の軸だが、台帳が比べるのは常に**戦闘の地平での戦果**なので、
            # そことは独立に地平 `ps.MAX_TIME` で測る。倒し切れば 0 になり、
            # 順位は第2項の決着AVに引き継がれる（辞書式）。
            # **観測専用。** 順位付け・枝刈り・受理には一切入れない。
            if abs(ps.MAX_TIME - budget) < EPS:
                final_hp = remaining_hp_at(result, budget, capacity)
            else:
                final_hp = remaining_hp_at(result, ps.MAX_TIME, capacity)
            if (stats.best_final is None
                    or (final_hp, result.elapsed_av) < stats.best_final[1:3]):
                stats.best_final = (tuple(prefix), final_hp,
                                    result.elapsed_av, result.outcome)

            if result.outcome == "victory" and result.elapsed_av <= accept_limit:
                stats.seconds = time.time() - began
                return tuple(prefix), result, stats          # 見つけた

            if seen_best is None or result.elapsed_av < seen_best[1]:
                seen_best = (tuple(prefix), result.elapsed_av, result.outcome)

            probe = plan.probe
            if probe is None:
                continue            # 台本が戦闘を終わらせた。伸ばす先が無い

            if "time" in use_filter and probe["elapsed"] > budget + EPS:
                stats.pruned_time += 1
                continue
            if "resource" in use_filter and reqs:
                if not can_potentially_reach(board, probe, budget, reqs):
                    stats.pruned_resource += 1
                    continue

            index = len(prefix)
            if index >= len(plan.trace):
                continue
            score = remaining_hp_at(result, budget, capacity)
            key = group_key(board, plan, mode=key_mode)
            for option in plan.trace[index].options:
                children.append((score, key, tuple(prefix) + (option,)))

        if not children:
            break
        # 予算終端の残HPが小さい順に、組を巡回しながら取る。
        children.sort(key=lambda c: (c[0], ps.script_sort_key(c[2])))
        before = len(children)
        frontier = spread(children, width)
        if len(frontier) < before:
            stats.dropped += before - len(frontier)
            stats.truncated = True
        if verbose:
            print(f"  深さ{depth + 1:>3}  枝{len(frontier):>6}  戦闘{stats.battles:>7}  "
                  f"刈り(時間){stats.pruned_time:>6} (資源){stats.pruned_resource:>6}")
    stats.seconds = time.time() - began
    return None, seen_best, stats


def chokudai(board, budget, reqs, max_depth=200, max_battles=200_000,
             use_filter=("time", "resource"), verbose=True,
             key_mode="fingerprint", max_seconds=None,
             per_depth=1, priority="score", group=False, depth_window=None):
    """
    深さごとに優先度付きキューを持ち、**捨てずに後回しにする**。

    なぜ要るか
    ----------
    順位付けは浅い層で**構造的に**誤る。`COMBAT_THEORY` 定理6.1 が
    「決着がバースト的であるとき、進行を測るいかなる単調指標も蓄積期の最適解を
    下位に置く」と述べ、系6.4 が「先読みは資源が足りない深さでは空になる」と続ける。
    実測でも深さ12（AV41.38、溜め始めた直後）で正解が44件に負け、7.4 AV の実損が
    出ている（`../_archive/solver_docs/HANDOFF_v25_closure.md` §6-4）。

    ビームはその誤った順位で**確定的に捨てる**ので、誤りが枝の恒久的な喪失になる。
    捨てずにキューへ残せば、誤りは**遅延**にしかならない。否定リスト #10 が
    「効くのは幅ではなく**破棄の可逆性**」と書いているのはこの区別である。

    副産物として**幅というパラメータが消える**（実効的な幅は「何巡できたか」で
    事後的に決まる）。1巡が浅い層から深い層まで一気に触るので、早い時点から
    完成した台本が得られる＝**構造的に anytime**。

    直らないもの
    ------------
    **順位の盲目さは直らない。** 変えるのは誤った順位の帰結だけで、
    浅い層でスコアが区別できないことはそのまま残る。そこが効くかを見るために
    `priority` と `group` を振れるようにしてある。

    変種
    ----
    | 引数 | 意味 |
    |---|---|
    | `per_depth` | 1巡で各深さから何本伸ばすか。1 は細かく anytime、大きいと粗い |
    | `priority` | `score`＝予算終端の残HP順 / `fifo`＝順位を付けない |
    | `group` | 真なら1巡の中で組（局面の指紋）を巡回し、同じ組から偏って取らない |
    | `depth_window` | 1巡で触る深さを**最深部から数えて何層まで**にするか。`None` は全層 |

    `priority="fifo"` は「スコアは本当に効いているのか」を測るための対照である。
    差が出なければ、浅い層の順位付けは無意味だったことになる。

    `depth_window` — ビームとの間を連続にする軸
    -------------------------------------------
    v35 の実測で、素の chokudai は `4.5M×3` に**到達できなかった**（4変種すべてが
    3,000戦闘を使い切って 76.6 止まり。ビームは 1,693戦闘で 63.3）。
    枝刈りは両者で同一なので、差は刈り方ではない。

    数えると**本数は足りている**。`per_depth=1` なら深さ24 を約101回伸ばせており、
    ビームの88本を上回る。違うのは**前線の凝集度**である。ビームが深さ24 で触る
    88本は「深さ23 で残した88本の子」＝連結した一本の前線だが、chokudai の101本は
    全巡回にわたる多数の親から散らばって選ばれる。順位が浅い層で盲目（定理6.1）な
    以上、散らばりは実質的な無作為抽出になる。

        ビーム      凝集度 最大 / 可逆性 なし
        chokudai    凝集度 なし / 可逆性 最大

    **両者は同じ軸の両端**である。1巡で触る深さを最深部の窓に限れば、前線を
    凝集させながら古いキューは保持したまま（可逆性は残る）にできる。
    `depth_window=1` はビームに近づき、`None` は素の chokudai に戻る。

    戻り値は `search` と同じ `(見つけた台本 or None, 情報, Stats)`。
    """
    stats = Stats()
    began = time.time()
    capacity = enemy_capacity()
    seen_best = None
    accept_limit = round(budget, 1) + EPS      # 丸めの罠。`search` と同じ理由
    order = 0                                  # FIFO 用の通し番号

    # 深さごとのキュー。要素は `(優先度, 通し番号, 台本, 親の組)`。
    # 通し番号は同点の解き方を決定的にするために入れる（無いと実行ごとに変わる）。
    queues = [[] for _ in range(max_depth + 2)]
    heapq.heappush(queues[0], (0.0, order, (), None))
    order += 1

    while True:
        progressed = False
        # 窓を使うときは、**最深の非空キューから数えて `depth_window` 層**だけを触る。
        # 浅い層のキューは捨てずに残るので、可逆性は失われない（後の巡回で戻れる）。
        low = 0
        if depth_window is not None:
            deepest = max((d for d, q in enumerate(queues) if q), default=0)
            low = max(0, deepest - depth_window + 1)
        for depth in range(low, max_depth):
            queue = queues[depth]
            if not queue:
                continue
            taken = []
            deferred = []          # 組が重なって今回は見送ったもの
            seen_groups = set()
            while queue and len(taken) < per_depth:
                item = heapq.heappop(queue)
                if group and item[3] is not None and item[3] in seen_groups:
                    deferred.append(item)
                    continue
                if item[3] is not None:
                    seen_groups.add(item[3])
                taken.append(item)
            for item in deferred:
                heapq.heappush(queue, item)

            for _score, _order, prefix, _key in taken:
                if stats.battles >= max_battles:
                    stats.truncated = True
                    stats.stopped_by = "battles"
                    stats.seconds = time.time() - began
                    return None, seen_best, stats
                if (max_seconds is not None
                        and time.time() - began >= max_seconds):
                    stats.truncated = True
                    stats.stopped_by = "time"
                    stats.seconds = time.time() - began
                    return None, seen_best, stats

                before = SIMULATIONS
                result, plan = evaluate(prefix)
                stats.battles += SIMULATIONS - before
                stats.evaluations += 1
                progressed = True

                # 目的関数の第1項。`search` と同じ（観測専用）
                if abs(ps.MAX_TIME - budget) < EPS:
                    final_hp = remaining_hp_at(result, budget, capacity)
                else:
                    final_hp = remaining_hp_at(result, ps.MAX_TIME, capacity)
                if (stats.best_final is None
                        or (final_hp, result.elapsed_av) < stats.best_final[1:3]):
                    stats.best_final = (tuple(prefix), final_hp,
                                        result.elapsed_av, result.outcome)

                if (result.outcome == "victory"
                        and result.elapsed_av <= accept_limit):
                    stats.seconds = time.time() - began
                    return tuple(prefix), result, stats

                if seen_best is None or result.elapsed_av < seen_best[1]:
                    seen_best = (tuple(prefix), result.elapsed_av, result.outcome)

                probe = plan.probe
                if probe is None:
                    continue
                if "time" in use_filter and probe["elapsed"] > budget + EPS:
                    stats.pruned_time += 1
                    continue
                if "resource" in use_filter and reqs:
                    if not can_potentially_reach(board, probe, budget, reqs):
                        stats.pruned_resource += 1
                        continue

                index = len(prefix)
                if index >= len(plan.trace) or depth + 1 > max_depth:
                    continue
                # **子は親のスコアと組を引き継ぐ**（`search` と同じ）。
                # 子自身のスコアは、伸ばして1戦闘走らせるまで分からない。
                score = remaining_hp_at(result, budget, capacity)
                key = group_key(board, plan, mode=key_mode)
                for option in plan.trace[index].options:
                    child = tuple(prefix) + (option,)
                    rank = order if priority == "fifo" else score
                    heapq.heappush(queues[depth + 1], (rank, order, child, key))
                    order += 1

        if not progressed:
            break                  # 全キューが空。木を尽くした
        if verbose:
            alive = sum(len(q) for q in queues)
            print(f"  巡回  戦闘{stats.battles:>7}  待ち{alive:>7}  "
                  f"刈り(時間){stats.pruned_time:>6} (資源){stats.pruned_resource:>6}")

    stats.seconds = time.time() - began
    return None, seen_best, stats


# ============================================================
# 検証 — 許容性の機械検査
# ============================================================

def load_known_script(path="log/best_search_633.txt"):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as handle:
        return tuple(ast.literal_eval(handle.read().strip()))


def verify(board, verification_budget, reqs):
    """
    **既知の最適解の全前置に対して、フィルターが一度も False を返さないこと。**

    1件でも出たらフィルターは不許容で、探索は間違った答えを返す。
    実際、E6 と即行動の欠落でこの検査は落ちる（4 EP の差だった）。
    合計だけでなく内訳も出すのは、**項目の欠落は合計を見ても分からない**ため。
    """
    known = load_known_script()
    if known is None:
        print("  基準の台本が無い（log/best_search_633.txt）。検査を飛ばす")
        return True
    print(f"  基準の台本 {len(known)}手  検査地平 {verification_budget}  要件 {reqs}")
    ok = True
    worst = None
    for n in range(len(known) + 1):
        result, plan = evaluate(known[:n])
        if plan.probe is None:
            continue
        detail = {}
        passed = can_potentially_reach(
            board, plan.probe, verification_budget, reqs, detail)
        for name in ("Saber", "Tribbie"):
            d = detail.get(name)
            if not d:
                continue
            margin = d["現在"] + d["未来の上限"] - d["必要"]
            if worst is None or margin < worst[0]:
                worst = (margin, n, name, dict(d))
        if not passed:
            ok = False
            print(f"    **不許容** 前置{n}手で False: {detail.get('reason')}")
            for name in ("Saber", "Tribbie"):
                if name in detail:
                    print(f"      {name}: {detail[name]}")
    if worst:
        margin, n, name, d = worst
        print(f"  最も際どい点: 前置{n}手 {name}  余裕 {margin:+.1f} EP")
        print(f"    現在 {d['現在']:.0f} + 未来 {d['未来の上限']:.0f} "
              f"vs 必要 {d['必要']:.0f}（残り {d['残り']:.2f} AV）")
    print("  " + ("通過（切ってはいけない枝を切っていない）" if ok else "**失格**"))
    return ok


def self_check(board):
    """フィルターの部品が上に倒せているかを個別に見る。"""
    print("  E6 の扱い")
    for n in (1, 2, 3, 4):
        naive = board.energy["max_ep"][board.saber] * n
        print(f"    必殺{n}回  素朴 {naive:>6.0f} EP  "
              f"E6込み {needed_energy(board, board.saber, n):>6.0f} EP")
    print("  手番数の上限（AP=0 から、前倒し無しの場合）")
    for av in (10.0, 20.0, 63.3, 90.0):
        print(f"    残り {av:>5.1f} AV  "
              + "  ".join(f"{board.names[i]}={max_turns_in(av, board.spd[i])}"
                          for i in range(len(board.names))))


def parse_reqs(text):
    out = {}
    for part in (text or "").replace(" ", "").split(","):
        if not part:
            continue
        key, _, value = part.partition("=")
        out[key] = int(value or 1)
    return out


def main():
    parser = argparse.ArgumentParser(description="予算固定の実行可能性探索")
    parser.add_argument("--hp", type=int, default=4_500_000)
    parser.add_argument("--budget", type=float, default=10000.0 / 158.0,
                        help="予算 T（既定は敵の初回手番 63.2911）")
    parser.add_argument("--reqs", default="hawk=2,ddd=1",
                        help="要件。例 hawk=2,ddd=1")
    parser.add_argument("--filter", default="time,resource",
                        help="使うフィルター。time / resource / time,resource")
    parser.add_argument("--width", type=int, default=0, help="0で打ち切りなし")
    parser.add_argument("--max-depth", type=int, default=200)
    parser.add_argument("--max-battles", type=int, default=200_000)
    parser.add_argument("--seconds", type=float, default=None,
                        help="壁時計での打ち切り。既定は無効。"
                             "有効にすると結果が機械に依存する（比較は戦闘数で）")
    parser.add_argument("--key", choices=("fingerprint", "ep"),
                        default="fingerprint",
                        help="枝を散らす組。fingerprint=決定点の局面(v34) / ep=EP階級(v33)")
    parser.add_argument("--verify", action="store_true", help="許容性の検査だけ行う")
    args = parser.parse_args()

    board = Board(args.hp)
    reqs = parse_reqs(args.reqs)
    use = tuple(s for s in args.filter.replace(" ", "").split(",") if s)

    print("=" * 70)
    print(f"予算固定の探索  HP={args.hp:,}  予算={args.budget:.4f}  "
          f"要件={reqs}  フィルター={use}")
    print()

    print("フィルターの自己点検")
    self_check(board)
    print()
    print("許容性の検査")
    # フィルターの自己検査は探索対象の予算とは分離する。対象予算に解が
    # 存在しない場合でも検査を成立させ、既知の到達時刻を探索パラメータへ
    # 戻さないため、仕様上のシミュレーション地平だけを使う。
    ok = verify(board, ps.MAX_TIME, reqs)
    print()
    if args.verify:
        return
    if not ok:
        print("フィルターが不許容なので探索しない。先に直すこと。")
        return

    began = time.time()
    found, info, stats = search(board, args.budget, reqs, width=args.width,
                                max_depth=args.max_depth,
                                max_battles=args.max_battles, use_filter=use,
                                key_mode=args.key, max_seconds=args.seconds)
    print()
    if found is not None:
        script, result, _ = found, info, stats
        print(f"**可能** {result.elapsed_av} AV / {len(script)}手")
        print(f"  {list(script)}")
    else:
        print(f"**見つからず** 最良 {info[2]} {info[1]} AV" if info else "**見つからず**")
        if stats.truncated:
            print("  （打ち切りに当たっているので「不可能」とは言えない）")
    print(f"  戦闘{stats.battles}  刈り(時間){stats.pruned_time} "
          f"(資源){stats.pruned_resource}  {time.time() - began:.1f}秒")


if __name__ == "__main__":
    main()
