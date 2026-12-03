"""
セイバーの行動フロー確認。

炉心共鳴 → 強化スキル → 即行動 → 必殺技 → 強化通常 の流れが
意図通りに回っているかを、セイバーの行動だけ抜き出して表示する。
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

from core.engine import Party, Enemy, run_simulation
from core.stats import EnemyStats
from characters import saber
from gear import HAWK_4PC, SALSOTTO, ATK_CRIT


def main(initial_energy: float = 250, max_time: float = 500):
    main_char = saber(relics=HAWK_4PC, ornament=SALSOTTO, substats=ATK_CRIT)
    main_char.energy = initial_energy

    party = Party(members=[main_char], shared_sp=3)
    enemies = [Enemy(name=f"Enemy_{i}", spd=90, hp=999999, max_hp=999999,
                     stats=EnemyStats(level=80, max_toughness=300, weaknesses=("wind",)))
               for i in (1, 2, 3)]

    result = run_simulation(party, enemies, max_time=max_time)

    print(f"{'AV':>7}  {'action':<16} {'EP':>7}  {'SP':>2}")
    print("-" * 38)
    for r in result.rows:
        if r["actor"] != "Saber":
            continue
        print(f"{r['elapsed_av']:>7}  {r['action']:<16} {str(r['energy_after']):>7}  {r['sp_after']:>2}")





# ============================================================
# 即行動の不発条件（v23）
# ============================================================

class _StubParty:
    """`check_instant_action` が触るのは gain_sp だけ。"""
    def __init__(self):
        self.sp = 0
    def gain_sp(self, amount: int = 1):
        self.sp += amount


class _StubContext:
    """同じく immediate_action だけ。呼ばれた回数を数える。"""
    def __init__(self):
        self.party = _StubParty()
        self.immediate_calls = 0
    def immediate_action(self, character):
        self.immediate_calls += 1


def test_instant_action_wasted_during_own_turn():
    """
    未消化の手番を持っている間は即行動が発動しないこと。

    セイバーのターンが始まってから通常/スキル/強化通常を使うまでの間に
    条件が成立しても、与えられる行動は既にある手番と重なるだけで増えない。
    魔力放出は消費されるが、行動は増えない。
    SPは即行動の有無に関わらず入る。バフのターン消費も増えない
    （減算はターン処理だけが行うので、ターンが発生しない以上動かない）。

    v22 まではここで即行動が発動していた。4.5M×3体のシナリオで、
    味方の必殺技がセイバーのターン開始フック中に発動して条件を満たし、
    本来無い行動が1つ増えて撃破AVが 126.6 から 74.0 まで縮んでいた。
    実戦闘のログでこの経路を踏む台本は限られるため、
    回帰ケースではなく判定関数そのものをここで固定する。
    """
    from characters.saber_kit import check_instant_action, ULT_ENERGY_COST, _set_core

    # --- 手番が未消化なら発動しない ---
    char = saber(relics=HAWK_4PC, ornament=SALSOTTO, substats=ATK_CRIT)
    char.energy = ULT_ENERGY_COST
    _set_core(char, 1)
    char.custom_state["enhanced_basic_ready"] = False
    char.custom_state["mana_burst"] = True
    char.custom_state["turn_action_pending"] = True
    ctx = _StubContext()
    check_instant_action(char, ctx)
    assert ctx.immediate_calls == 0, "手番が未消化なのに即行動が発動した"
    assert ctx.party.sp == 1, "即行動が抑止されてもSPは入るはず"
    assert char.custom_state["mana_burst"] is False, \
        "魔力放出が消費されていない（次の通知で二重に発動する）"

    # --- 手番を消化済みなら発動する ---
    char2 = saber(relics=HAWK_4PC, ornament=SALSOTTO, substats=ATK_CRIT)
    char2.energy = ULT_ENERGY_COST
    _set_core(char2, 1)
    char2.custom_state["enhanced_basic_ready"] = False
    char2.custom_state["mana_burst"] = True
    char2.custom_state["turn_action_pending"] = False
    ctx2 = _StubContext()
    check_instant_action(char2, ctx2)
    assert ctx2.immediate_calls == 1, "手番の外なのに即行動が発動しない"
    assert ctx2.party.sp == 1, "即行動と一組のSPが入っていない"

    # --- 強化通常しか使えない状態では発動しない（v22 から変わらず） ---
    char3 = saber(relics=HAWK_4PC, ornament=SALSOTTO, substats=ATK_CRIT)
    char3.energy = ULT_ENERGY_COST
    _set_core(char3, 1)
    char3.custom_state["enhanced_basic_ready"] = True
    char3.custom_state["mana_burst"] = True
    char3.custom_state["turn_action_pending"] = False
    ctx3 = _StubContext()
    check_instant_action(char3, ctx3)
    assert ctx3.immediate_calls == 0, "強化通常待ちなのに即行動が発動した"
    assert ctx3.party.sp == 0, "条件が成立していないのにSPが入った"

    print("  ✓ 即行動の不発条件（未消化の手番 / 強化通常待ち）とSPの扱い")




# ============================================================
# 必殺技の発動順（v24）
# ============================================================

def test_ultimate_order_is_plannable():
    """
    同じ瞬間に複数がEP満タンのとき、**どの順番も台本で指定できる**こと。

    v23 まではキャラごとの真偽値で判定していたため、先に聞かれた側を保留すると
    その時刻に二度と聞かれなかった。「他人が撃ち終わったので聞き直す」契機が
    無かったため（実測: 150台本中251件で再判定が来ない）。
    結果、トリビーの結界を刃の必殺技に乗せる組み立てが表現できなかった。

    v24 は「今この瞬間、誰が撃つか」を1つの決定点にした。既定値は
    キットの方針 + 優先度（トリビー4 > フォフォ3 > 刃2 > セイバー1）だが、
    **どちらもヒューリスティックにすぎず、台本は候補の誰でも指名できる。**
    """
    from core.engine import Enemy, run_simulation
    from core.stats import EnemyStats
    from core.rng import SimSettings, CRIT_EXPECTED
    from core.policies import Plan
    from characters.plan_options import action_options
    from characters import saber, tribbie, huohuo, mortenax_blade
    from gear import (HAWK_4PC, SALSOTTO, SPRIGHTLY_VONWACQ, ATK_CRIT_FULL,
                      HP_CRIT_FULL, dance_dance_dance, quid_pro_quo,
                      resolution_shines_as_pearls_of_sweat)

    def party():
        return Party(members=[
            saber(relics=HAWK_4PC, ornament=SALSOTTO, substats=ATK_CRIT_FULL,
                  use_technique=True),
            tribbie(relics=HAWK_4PC, ornament=SPRIGHTLY_VONWACQ,
                    substats=HP_CRIT_FULL, use_technique=True,
                    light_cone=dance_dance_dance(5)),
            huohuo(relics=HAWK_4PC, ornament=SPRIGHTLY_VONWACQ,
                   substats=HP_CRIT_FULL, use_technique=True,
                   light_cone=quid_pro_quo(5)),
            mortenax_blade(relics=HAWK_4PC, ornament=SPRIGHTLY_VONWACQ,
                           substats=HP_CRIT_FULL, use_technique=True,
                           light_cone=resolution_shines_as_pearls_of_sweat(5)),
        ], shared_sp=3)

    def run(script):
        p = party()
        plan = Plan(tuple(script), options_fn=action_options)
        plan.attach(p)
        enemies = [Enemy(name=f"E{i}", spd=158, hp=4_500_000, max_hp=4_500_000,
                         flat_damage=2500,
                         stats=EnemyStats(level=80, max_toughness=300,
                                          weaknesses=("wind", "fire")))
                   for i in (1, 2, 3)]
        result = run_simulation(p, enemies, max_time=600,
                                settings=SimSettings(crit_mode=CRIT_EXPECTED))
        return result, plan

    _res, plan = run([])
    base = [d.chosen for d in plan.trace]

    # 候補が2人以上ある決定点を探す
    multi = [d for d in plan.trace
             if d.kind == "ultimate_order" and len(d.options) > 2]
    assert multi, "同時に複数が満タンになる決定点が見つからない（試験の前提が崩れている）"
    target = multi[0]
    names = [o for o in target.options if o is not None]
    assert len(names) >= 2

    # その決定点で、候補それぞれを先頭に指名できること
    for pick in names:
        _r, p2 = run(base[:target.index] + [pick])
        # 指名した決定点から後だけを見る。同じAVでも、それより前の決定点
        # （候補が1人だけの必殺技など）は指名と関係なく先に撃っている。
        fired = [d.chosen for d in p2.trace
                 if d.kind == "ultimate_order"
                 and d.index >= target.index
                 and abs(d.elapsed_av - target.elapsed_av) < 1e-9
                 and d.chosen is not None]
        assert fired and fired[0] == pick, \
            f"{pick} を先に撃たせられない: 実際の順 {fired}"
        # 指名しなかった側も、同じ瞬間に続けて撃てること
        others = [n for n in names if n != pick]
        assert any(o in fired for o in others), \
            f"{pick} の後に {others} が同じ瞬間に撃てていない: {fired}"

    # 既定値が優先度どおりであること（トリビーが候補にいれば必ず先頭）
    for d in plan.trace:
        if d.kind == "ultimate_order" and "Tribbie" in d.options:
            assert d.chosen in ("Tribbie", None), \
                f"優先度が効いていない: {d.options} → {d.chosen}"

    print("  ✓ 必殺技の発動順が台本で指定できる（既定は優先度）")


if __name__ == "__main__":
    test_instant_action_wasted_during_own_turn()
    test_ultimate_order_is_plannable()
    print()
    main()
