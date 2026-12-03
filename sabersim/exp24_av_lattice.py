"""
実験24 — 到達しうる行動値の格子を、戦闘を走らせずに列挙する。

なぜこれができるか
------------------
`action_point` を書き換える箇所は全コードベースで7つしかなく、種類は4つに閉じている。

    core/simulation.py:224   ap += 速度 × dt              進行（唯一の連続変化）
    core/simulation.py:230   ap -= AP_THRESHOLD           手番の消費
    core/context.py:515      ap  = AP_THRESHOLD           immediate_action
    core/context.py:523      ap  = min(閾値, ap + 閾値×p) advance_action
    core/context.py:532      ap -=             閾値×p   delay_action（負値を許す）
    core/simulation.py:123 / 261, core/context.py:394 / 429 / 447   ap = 0（初期化）

**速度は傾きにしか現れず、AP には現れない。** 前倒し・遅延も `10000 × pct` の
定数で、速度に依存しない（`advance_action` のコメント参照）。
したがって到達しうる時刻の集合は、離散事象をいつ起こすかの選び方だけで決まる木になる。

`characters/` と `gear/` から AP を動かすのは6か所だけ:

    relic_sets:38 / 71   戦闘開始時の前倒し（定数・1回）
    saber_kit:259        セイバーの即行動
    light_cones:77       ダンス！×3 の全体前倒し
    context:583          弱点撃破の遅延（敵）
    mortenax:218         E1 のカウントダウン遅延

厳密には解けない
----------------
弱点撃破の遅延は靭性＝ダメージ計算に依存し、敵と味方の生死も行動バーを変える。
EPも「必殺技が撃てるか」を通じて即行動・前倒しに繋がる。厳密に解くには
結局シミュレータが要る。

**そこで上位集合を列挙する。** 事象の発動条件（EP・靭性・HP）を全部無視し、
「いつでも起こせる／起こさなくてよい」と緩める。得られる集合は真の到達可能時刻を
必ず含む。予算 T の候補として使う分には、到達できない T が混ざっても
試して失敗するだけなので実害がない。

段階的に緩める
--------------
どの事象が爆発を起こすかを切り分けるため、緩和を積み上げる。

    level 0/1  進行と手番のみ
    level 2    + 必殺技の束（鷹4の本人前倒し / ダンス！×3 の全体前倒し）
    level 3    + セイバーの即行動
    level 4    + 弱点撃破の遅延（敵1体ずつ）
    level 5    + 敵の死亡

速度バフ（フォフォの厄払い +12%）は**開始時の状態のまま固定**する。
現実の戦闘でこれが切れることはほぼ無い、という前提を置いた
「条件つきの上位集合」である。`--allow-spd-toggle` で自由変数に戻せるが、
そうすると偽の時刻が大量に湧く（64AVまでで 8点 → 34点）。速度の切り替えは
APを飛ばすのではなく**進行の傾きを変える**ので、同じAPから出発しても
到達時刻が連続的にずれ、密集を作る。

    python3 exp24_av_lattice.py --horizon 120 --observe-width 8
    python3 exp24_av_lattice.py --level 3 --horizon 200 --max-states 2000000

検証
----
**実探索で観測された手番時刻が、列挙した集合に全部入っていること。**
入っていなければモデルに穴がある。`--observe-width` で対照を取る。
"""

import argparse
import heapq
import math
import itertools

from core.engine import Buff, current_spd
from core.simulation import run_simulation
from core.entities import AP_THRESHOLD, BREAK_DELAY_PCT, current_energy_regen
from core.stats import Stats
import characters.huohuo_kit as huohuo_kit
import characters.saber_kit as saber_kit
import characters.tribbie_kit as tribbie_kit
import characters.mortenax_blade_kit as mortenax_blade_kit
import gear.light_cones as light_cones
import gear.relic_sets as relic_sets
import plan_search as ps


EPS = 1e-9
ROUND = 6          # 状態の同一視に使う丸め桁。これで合流させる


# ============================================================
# 盤面の定数をエンジンから借りる
# ============================================================

def measure_start():
    """
    戦闘開始直後の AP と速度を**エンジンから実測する**。

    **手で模型を作らないこと。** 初期APは遺物の前倒し（`relic_sets` の鷹・
    ヴォンヴァーク）や秘技で決まり、速度バフは開始時点で既に乗っていることがある。
    実際に測ると次のようになる（4.5M シナリオ）:

        Saber          ap=   0   spd=119.62  ← 厄払いが最初から乗っている
        Tribbie        ap=4000   spd=137.75
        Huohuo         ap=4000
        MortenaxBlade  ap=4000   → 最初の手番が 39.9808（実測と一致）
        Enemy_*        ap=   0   spd=158

    `max_time=0` で走らせると、初期化だけ済んで手番を1つも取らずに返る。
    """
    party = ps.build_party()
    enemies = ps.build_enemies()
    run_simulation(party, enemies, max_time=0.0, settings=ps.SETTINGS)

    names = [m.name for m in party.members]
    ally_ap = [float(m.action_point) for m in party.members]
    spd_a = [float(current_spd(m)) for m in party.members]

    # 厄払いの速度バフを外した側の速度。開始時に乗っていれば外し、
    # 乗っていなければ足して測る。どちらが「素」かはここでは決めない。
    for member in party.members:
        member.buffs = [b for b in member.buffs
                        if b.name != huohuo_kit.EXORCISM_SPD_SOURCE]
    spd_off = [float(current_spd(m)) for m in party.members]
    for member in party.members:
        member.buffs.append(Buff(name=huohuo_kit.EXORCISM_SPD_SOURCE,
                                 duration=99,
                                 stats=Stats(spd_pct=huohuo_kit.E1_ALLY_SPD_PCT),
                                 tick_timing="turn_end", owner=member))
    spd_on = [float(current_spd(m)) for m in party.members]

    wave = _flat_enemies()
    enemy_names = [e.name for e in wave]
    enemy_ap = [float(e.action_point) for e in wave]
    enemy_spd = [float(current_spd(e)) for e in wave]
    # 開始時にバフが乗っていたか（実測の速度がどちら側に一致するか）
    started_on = all(abs(a - b) < 1e-6 for a, b in zip(spd_a, spd_on))
    return {"ally_names": names, "ally_ap": ally_ap,
            "spd_off": spd_off, "spd_on": spd_on, "started_on": started_on,
            "enemy_names": enemy_names, "enemy_ap": enemy_ap, "enemy_spd": enemy_spd}


def measure_energy():
    """
    EPの各種パラメータを**エンジンと編成から実測する**。手で書かない。

    `core/energy.py` の表が基本:
        basic / enhanced_basic  +20 × 回復効率
        skill                   +30 × 回復効率
        ultimate                 +5 × 回復効率
        hit_taken（被弾）        +5 × 回復効率
        enemy_defeated          +10

    表の外の付与は**全部「最大限もらえる」側に倒す**（上位集合を保つため）:
        トリビーの小石   味方の攻撃1体命中につき +1.5。敵の数だけ当たったとする
        刃の天賦         +25。毎手番もらえるとする
        フォフォの必殺   味方全体に最大EPの20%
        セイバーの光円錐 必殺後に最大EPの10%
        撃破ボーナス     +10。常にもらえるとする
        光円錐の乱数付与 対象が乱数。誰にでも入るとする
    """
    party = ps.build_party()
    run_simulation(party, ps.build_enemies(), max_time=0.0, settings=ps.SETTINGS)
    n_enemy = len(_flat_enemies())

    names, max_ep, ep0, per_turn, per_hit, on_ult_self = [], [], [], [], [], []
    for member in party.members:
        regen = float(current_energy_regen(member))
        names.append(member.name)
        max_ep.append(float(member.max_energy))
        ep0.append(float(member.energy))

        # 自分の手番で得られる最大。スキル30 が基本だが、上書きがあれば見る。
        best = max([30.0] + [float(v[0]) for v in member.energy_gain.values()])
        gain = best * regen
        if member.name == "Tribbie":
            gain += tribbie_kit.PEBBLE_EP_PER_HIT * n_enemy * regen
        if member.name == "MortenaxBlade":
            gain += mortenax_blade_kit.TALENT_EP_RECOVER * regen
        per_turn.append(gain)

        per_hit.append(5.0 * regen)          # 被弾。全員が毎回殴られるとする

        extra = 5.0 * regen                  # 必殺技を撃つこと自体
        if member.name == "Saber":
            extra += float(member.max_energy) * light_cones._CORONATION_EP_RECOVER_PCT
        on_ult_self.append(extra)

    huohuo_index = names.index("Huohuo") if "Huohuo" in names else -1
    saber_index = names.index("Saber") if "Saber" in names else -1

    # セイバーのEPは炉心共鳴が支配する（1層=EP8相当、味方の必殺技で+3）。
    # スキル分岐も「現在EP + 炉心×8 ≧ 360」で決まるので、EPと炉心は等価に扱える。
    # 上に倒して、**誰の必殺技でも**セイバーに 3層×8 = 24 相当が入るとする。
    core_per_ult = (saber_kit.CORE_EP_VALUE * 3.0) if saber_index >= 0 else 0.0

    return {"names": names, "max_ep": max_ep, "ep0": ep0,
            "per_turn": per_turn, "per_hit": per_hit,
            "on_ult_self": on_ult_self, "huohuo_index": huohuo_index,
            "huohuo_pct": huohuo_kit.ULT_EP_RESTORE_PCT,
            "saber_index": saber_index, "core_per_ult": core_per_ult,
            "saber_e6_ep": (saber_kit.ult_ep_recover(party.members[saber_index].eidolon)
                            if saber_index >= 0 else 0.0),
            "defeat_ep": 10.0}


def _flat_enemies():
    waves = ps.build_enemies()
    if waves and isinstance(waves[0], list):
        return list(waves[0])       # 第1ウェーブだけを見る
    return list(waves)


def gear_advances():
    """
    前倒しを起こす装備を**実際の編成から検出する**。手で定数を書かない。

    `effect_sources` に登録されたフック関数の名前で判別する。実測（4.5M）:

      全員が `_hawk_on_after_ultimate`  → 必殺技のあと自分を 25% 前倒し
      トリビーが `on_after_ultimate`(ダンス！×3) → 必殺技のあと味方全体を 24% 前倒し
      速度120以上の3人の「生命のウェンワーク」  → 開始時 40% 前倒し
        （= 初期AP 4000。`measure_start` が実測で拾うのでここでは扱わない）
    """
    party = ps.build_party()
    self_pct = None
    party_pct = None
    for member in party.members:
        for source in member.effect_sources:
            for key, func in source.items():
                name = getattr(func, "__name__", "")
                if name == "_hawk_on_after_ultimate":
                    self_pct = relic_sets.HAWK_ADVANCE_PCT
        cone = getattr(member, "kit", None)
    # ダンス！×3 は光円錐の閉包なので名前で判別できない。重畳は編成側の定数を読む。
    import hsr_sim
    import inspect
    src = inspect.getsource(hsr_sim.build_party)
    if "dance_dance_dance" in src:
        for level, pct in light_cones._DDD_ADVANCE_BY_SUPERIMPOSE.items():
            if f"dance_dance_dance({level})" in src:
                party_pct = pct
    return self_pct, party_pct


# ============================================================
# 列挙
# ============================================================

class Lattice:
    """
    到達しうる時刻の上位集合を、状態の合流つきで列挙する。

    状態は `(時刻, 全員のAP, 速度バフの有無, 生存している敵)`。
    **時刻を状態に含める。** 同じAPでも時刻が違えば以後の時刻が違うため。
    合流はこの4つ組の丸め値で行う。実測で手番時刻が35点しか出なかったのは
    この合流が実際に効いているからだと見ている。
    """

    def __init__(self, ally_spd_base, ally_spd_buffed, enemy_spd,
                 level, horizon, max_states, max_zero_steps,
                 self_advance_pct, party_advance_pct, energy,
                 start_ap, start_spd_on, saber_index, ddd_index,
                 allow_spd_toggle=False):
        self.ally_base = tuple(ally_spd_base)
        self.ally_buffed = tuple(ally_spd_buffed)
        self.enemy_spd = tuple(enemy_spd)
        self.start_ap = tuple(start_ap)
        self.start_spd_on = bool(start_spd_on)
        self.n_ally = len(ally_spd_base)
        self.n_enemy = len(enemy_spd)
        self.level = level
        self.horizon = horizon
        self.max_states = max_states
        self.max_zero_steps = max_zero_steps
        self.self_advance_pct = self_advance_pct
        self.party_advance_pct = party_advance_pct
        self.max_ep = tuple(energy["max_ep"])
        self.start_ep = tuple(energy["ep0"])
        self.per_turn = tuple(energy["per_turn"])
        self.per_hit = tuple(energy["per_hit"])
        self.on_ult_self = tuple(energy["on_ult_self"])
        self.huohuo_index = energy["huohuo_index"]
        self.huohuo_pct = energy["huohuo_pct"]
        self.core_per_ult = energy["core_per_ult"]
        self.saber_e6_ep = energy["saber_e6_ep"]
        self.allow_spd_toggle = allow_spd_toggle
        self.defeat_ep = energy["defeat_ep"]
        self.saber_index = saber_index
        self.ddd_index = ddd_index

        self.times = set()          # 手番が起きうる時刻
        self.turns = set()          # (時刻, 誰) の組
        self.seen = set()
        self.expanded = 0
        self.hit_cap = False

    # ---- 速度 ----

    def speeds(self, spd_on):
        allies = self.ally_buffed if spd_on else self.ally_base
        return allies + self.enemy_spd

    # ---- EP（上限側の見積もり）----

    def ep_round(self, values):
        """
        EPを1刻みで**切り上げて**丸める。

        丸めないと浮動小数のせいで状態がほとんど合流しない。切り上げるのは
        上位集合を保つため（EPを過小に見ると、実在する必殺技を切ってしまう）。
        上限を超えて持っても撃てる回数は増えないので、最大EPの2倍で頭を打つ。
        """
        out = []
        for i, v in enumerate(values):
            v = math.ceil(v - 1e-9)
            out.append(float(min(v, self.max_ep[i] * 2)))
        return tuple(out)

    def ep_after_turn(self, ep, actor):
        """手番を取ったぶんのEP。味方なら自分に、敵なら味方全員に被弾ぶん。"""
        ep = list(ep)
        if actor < self.n_ally:
            ep[actor] += self.per_turn[actor]
        else:
            for i in range(self.n_ally):
                ep[i] += self.per_hit[i]
        return self.ep_round(ep)

    # ---- 事象の一覧 ----

    def events(self, alive, ep):
        """
        手番の直後に起こしうる事象。**靭性とHPの条件は見ないが、EPは見る。**

        前倒しは必殺技に必ず付随するので、「必殺技1回」を1つの束にする。
        束の中身:
            鷹4       撃った本人を 25% 前倒し
            ダンス！×3 トリビーが撃ったときだけ、味方全体を 24% 前倒し
            即行動     セイバー（条件は見ないので、起きる／起きないの両方に分岐）

        **必殺技はEPが最大に達している者しか撃てない。** 初版は回数を手置きの
        定数で頭打ちにしていたため「4人が同時に撃つ」枝を大量に作っていたが、
        実戦でそれが稀なのはEPが足りないからである。EPを状態に持てば消える。
        """
        out = []
        if self.allow_spd_toggle:
            out.append(("spd_toggle", None))
        if self.level >= 2:
            for i in range(self.n_ally):
                if ep[i] >= self.max_ep[i] - 1e-9:
                    out.append(("ult", i))
                    if self.level >= 3:
                        out.append(("ult_immediate", i))
        if self.level >= 4:
            for i in sorted(alive):
                out.append(("break_delay", i))
        if self.level >= 5:
            for i in sorted(alive):
                out.append(("kill", i))
        return out

    def apply(self, kind, arg, ap, spd_on, alive, ep, phase):
        """
        `phase` はセイバーの必殺技回数 mod 3。

        **E6のEP300回復は「初回必殺技後、以降は3回ごと」。**
        これを毎回にすると、1回あたりの純収支が正になってセイバーが
        撃つほどEPが増える永久機関になり、列挙が発散する（実際にした）。
        上に倒すつもりで仕様を緩めると壊れる例。
        """
        ap = list(ap)
        ep = list(ep)
        if kind == "spd_toggle":
            spd_on = not spd_on
        elif kind in ("ult", "ult_immediate"):
            ep[arg] -= self.max_ep[arg]
            ep[arg] += self.on_ult_self[arg]
            if arg == self.huohuo_index:                   # フォフォ: 全体にEP付与
                for i in range(self.n_ally):
                    ep[i] += self.max_ep[i] * self.huohuo_pct
            if self.saber_index >= 0:                      # 炉心共鳴（誰の必殺でも溜まる）
                ep[self.saber_index] += self.core_per_ult
            if arg == self.saber_index and self.saber_e6_ep:
                if phase == 0:                             # 初回と、以降3回ごと
                    ep[arg] += self.saber_e6_ep
                phase = (phase + 1) % 3
            if self.self_advance_pct:                      # 鷹4: 撃った本人
                ap[arg] = min(AP_THRESHOLD,
                              ap[arg] + AP_THRESHOLD * self.self_advance_pct)
            if self.party_advance_pct and arg == self.ddd_index:
                for i in range(self.n_ally):               # ダンス！×3: 味方全体
                    ap[i] = min(AP_THRESHOLD,
                                ap[i] + AP_THRESHOLD * self.party_advance_pct)
            if kind == "ult_immediate":
                ap[self.saber_index] = AP_THRESHOLD
        elif kind == "break_delay":
            j = self.n_ally + arg
            ap[j] -= AP_THRESHOLD * BREAK_DELAY_PCT
        elif kind == "kill":
            alive = frozenset(alive - {arg})
            ap[self.n_ally + arg] = 0.0
            for i in range(self.n_ally):                   # 撃破ボーナス
                ep[i] += self.defeat_ep
        return tuple(ap), spd_on, alive, self.ep_round(ep), phase

    def instant_closure(self, ap, spd_on, alive, ep, phase):
        """
        時刻を進めずに到達できる状態の集合。

        必殺技は同じ瞬間に何本も続けて撃てるので、束の重ね掛けを許す。
        歯止めはEPが持つ（撃つたびに最大EPを引くので、無限には続かない）。
        """
        frontier = {(ap, spd_on, alive, ep, phase)}
        seen = set(frontier)
        while frontier:
            grown = set()
            for state in frontier:
                for kind, arg in self.events(state[2], state[3]):
                    nxt = self.apply(kind, arg, *state)
                    if nxt not in seen:
                        seen.add(nxt)
                        grown.add(nxt)
            if len(seen) > self.max_states:
                break
            frontier = grown
        return seen

    # ---- 本体 ----

    def run(self):
        start = (0.0, self.start_ap, self.start_spd_on,
                 frozenset(range(self.n_enemy)), 0, self.ep_round(self.start_ep), 0)
        heap = [start]
        self.seen.add(self._key(start))

        while heap:
            if len(self.seen) > self.max_states:
                self.hit_cap = True
                break
            t, ap, spd_on, alive, zero_steps, ep, phase = heapq.heappop(heap)
            if t > self.horizon + EPS:
                continue
            self.expanded += 1

            speeds = self.speeds(spd_on)
            units = list(range(self.n_ally)) + [self.n_ally + i for i in sorted(alive)]
            if not units:
                continue

            # 次に誰かが閾値へ届くまでの時間（core/simulation.pick_actor と同じ式）
            dt = min(max(0.0, (AP_THRESHOLD - ap[u]) / speeds[u]) for u in units)
            nt = t + dt
            if nt > self.horizon + EPS:
                continue
            if dt <= EPS:
                zero_steps += 1
                if zero_steps > self.max_zero_steps:
                    continue
            else:
                zero_steps = 0

            moved = list(ap)
            for u in units:
                moved[u] += speeds[u] * dt
            ready = [u for u in units if moved[u] >= AP_THRESHOLD - 1e-9]
            if not ready:
                continue
            actor = max(ready, key=lambda u: moved[u])
            moved[actor] -= AP_THRESHOLD

            self.times.add(round(nt, ROUND))
            self.turns.add((round(nt, ROUND), actor))

            ep_now = self.ep_after_turn(ep, actor)
            for nap, nspd, nalive, nep, nphase in self.instant_closure(
                    tuple(moved), spd_on, alive, ep_now, phase):
                state = (nt, nap, nspd, nalive, zero_steps, nep, nphase)
                key = self._key(state)
                if key in self.seen:
                    continue
                self.seen.add(key)
                heapq.heappush(heap, state)

        return self

    @staticmethod
    def _key(state):
        t, ap, spd_on, alive, _zero, ep, phase = state
        return (round(t, ROUND), tuple(round(v, ROUND) for v in ap),
                spd_on, alive, ep, phase)


# ============================================================
# 対照: 実探索で実際に起きた手番時刻
# ============================================================

def observed_turn_times(width, hp, score="av"):
    """
    実探索の全候補の決定点から、手番が起きた時刻を集める。

    `Decision.kind == "action"` が通常ターンの行動選択なので、
    その `elapsed_av` が手番の時刻そのもの。
    """
    ps.install_scenario(hp)
    ps.install_score(score)
    found = set()

    def observer(depth, children, kept, dropped, pruned, incumbent):
        for cand in children:
            for decision in cand.trace:
                if decision.kind == "action":
                    found.add(round(decision.elapsed_av, ROUND))

    previous = ps.install_observer(observer)
    try:
        best, _root, _inc, stats = ps.search(width=width, workers=1, verbose=False)
    finally:
        ps.install_observer(previous)
    return found, stats, best


def covered(observed, lattice_times, tol=1e-3):
    """観測点が格子に含まれるか。丸め差を吸うために許容差で照合する。"""
    grid = sorted(lattice_times)
    missing = []
    for value in sorted(observed):
        import bisect
        i = bisect.bisect_left(grid, value)
        ok = False
        for j in (i - 1, i, i + 1):
            if 0 <= j < len(grid) and abs(grid[j] - value) <= tol:
                ok = True
                break
        if not ok:
            missing.append(value)
    return missing


# ============================================================
# 入口
# ============================================================

def main():
    parser = argparse.ArgumentParser(description="行動値格子の上位集合を列挙する")
    parser.add_argument("--hp", type=int, default=4_500_000)
    parser.add_argument("--horizon", type=float, default=120.0, help="列挙する時刻の上限")
    parser.add_argument("--level", type=int, default=-1,
                        help="緩和の段階。既定は 0..5 を全部測る")
    parser.add_argument("--max-states", type=int, default=400_000)
    parser.add_argument("--max-zero-steps", type=int, default=6)
    parser.add_argument("--allow-spd-toggle", action="store_true",
                        help="速度バフの ON/OFF を自由変数として扱う（既定は常時ONで固定）")

    parser.add_argument("--observe-width", type=int, default=0,
                        help="実探索を回して観測点と突き合わせる（0で行わない）")
    args = parser.parse_args()

    ps.install_scenario(args.hp)
    start = measure_start()
    self_pct, party_pct = gear_advances()
    energy = measure_energy()

    n_ally = len(start["ally_names"])
    names = start["ally_names"]
    saber_index = names.index("Saber") if "Saber" in names else 0
    ddd_index = names.index("Tribbie") if "Tribbie" in names else -1
    start_ap = tuple(start["ally_ap"]) + tuple(start["enemy_ap"])

    print("=" * 74)
    print(f"実験24 行動値格子  HP={args.hp:,}  地平={args.horizon}  "
          f"AP閾値={AP_THRESHOLD:g}  撃破遅延={BREAK_DELAY_PCT:g}")
    print("戦闘開始直後の実測（max_time=0 で初期化だけ走らせて読む）")
    for i, name in enumerate(start["ally_names"]):
        spd = start["spd_on"][i] if start["started_on"] else start["spd_off"][i]
        print(f"  {name:<16} ap={start['ally_ap'][i]:>8.1f}  "
              f"厄払い無={start['spd_off'][i]:>9.4f} 有={start['spd_on'][i]:>9.4f}  "
              f"最初の手番={(AP_THRESHOLD - start['ally_ap'][i]) / spd:>8.4f}")
    for i, name in enumerate(start["enemy_names"]):
        print(f"  {name:<16} ap={start['enemy_ap'][i]:>8.1f}  "
              f"spd={start['enemy_spd'][i]:>9.4f}{'':>22}  "
              f"最初の手番={(AP_THRESHOLD - start['enemy_ap'][i]) / start['enemy_spd'][i]:>8.4f}")
    print(f"開始時に厄払いの速度バフ: {'乗っている' if start['started_on'] else '乗っていない'}")
    print(f"前倒し: 鷹4(本人) {self_pct}   ダンス！×3(全体) {party_pct}   "
          f"必殺はEPで判定")
    print()

    observed = None
    if args.observe_width > 0:
        observed, stats, best = observed_turn_times(args.observe_width, args.hp)
        print(f"対照: 幅{args.observe_width} の実探索  戦闘{stats.battles}  "
              f"最良{best.elapsed_av}  観測された手番時刻 {len(observed)}点 "
              f"(最大 {max(observed):.3f})")
        print()

    levels = range(6) if args.level < 0 else [args.level]
    print(f"{'段階':>4}  {'時刻の数':>10}  {'状態の数':>12}  {'展開':>10}  "
          f"{'打切':>6}  観測点の被覆")
    for level in levels:
        lat = Lattice(ally_spd_base=start["spd_off"], ally_spd_buffed=start["spd_on"],
                      enemy_spd=start["enemy_spd"], level=level,
                      horizon=args.horizon, max_states=args.max_states,
                      max_zero_steps=args.max_zero_steps,
                      self_advance_pct=self_pct, party_advance_pct=party_pct,
                      energy=energy,
                      start_ap=start_ap, start_spd_on=start["started_on"],
                      saber_index=saber_index, ddd_index=ddd_index,
                      allow_spd_toggle=args.allow_spd_toggle).run()
        note = ""
        if observed is not None:
            inside = [v for v in observed if v <= args.horizon + 1e-3]
            missing = covered(inside, lat.times)
            note = f"{len(inside) - len(missing)}/{len(inside)}"
            if missing:
                note += f"  欠落 {[f'{v:.3f}' for v in missing[:6]]}"
        print(f"{level:>4}  {len(lat.times):>10,}  {len(lat.seen):>12,}  "
              f"{lat.expanded:>10,}  {'あり' if lat.hit_cap else '':>6}  {note}")

    print()
    print("註: 上位集合なので、真に到達できない時刻を含む。予算 T の候補としては")
    print("    それで害が無い（試して失敗するだけ）。1手番につき事象を最大1つに")
    print("    絞っているため、同時発動で生じる時刻は取りこぼしうる。")


if __name__ == "__main__":
    main()
