"""同時に行動可能になったときの順番（実機確認）を固定するテスト。

  1. ターン中の本人が最優先（ターンは途中で割り込まれない）
  2. 別のタイミングで行動可能になったなら、後からなった方が先
     （タイミング＝行動1つ。例: トリビーの必殺技でフォフォが0 → 刃の必殺技で
      セイバーが即行動 なら、セイバー → フォフォ）
  3. 同じタイミングで同時に0になったら、到達前の残り行動値が小さかった方が先
     （例: 舞！舞！舞！でセイバーとフォフォが同時に0）
  4. それも同じなら編成の左から
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

from core.context import BattleContext
from core.entities import AP_THRESHOLD, Character, Enemy, Party
from core.simulation import pick_actor
from core.stats import Stats, StatSources


def _ally(name, spd=100):
    return Character(name=name, stat_sources=StatSources(
        character=Stats(base_hp=1000, base_atk=100, base_spd=spd)), hp=1000)


def _ctx(*members):
    enemy = Enemy("Dummy", spd=1, hp=1e9, max_hp=1e9)
    return BattleContext(Party(list(members)), [enemy], [])


def _in_action(ctx, actor, effect):
    """effect を1つの行動（必殺技など）の中で起こす。"""
    scope = ctx.begin_action()
    effect()
    ctx.record_action(actor, "ultimate", [], [], scope, notify_attack=False)


def test_same_timing_smaller_remaining_goes_first_regardless_of_slot():
    left, right, caster = _ally("Left"), _ally("Right"), _ally("Caster")
    ctx = _ctx(left, right, caster)
    left.action_point = 2_000.0     # 残り 80 AV
    right.action_point = 6_000.0    # 残り 40 AV
    _in_action(ctx, caster, lambda: (ctx.advance_action(left, 1.0),
                                     ctx.advance_action(right, 1.0)))

    actor, _ = pick_actor(ctx, ctx.party, 0.0, 1_000.0)
    assert actor is right
    actor, _ = pick_actor(ctx, ctx.party, 0.0, 1_000.0)
    assert actor is left


def test_later_timing_goes_first():
    saber, huohuo, caster = _ally("Saber"), _ally("Huohuo"), _ally("Caster")
    ctx = _ctx(huohuo, saber, caster)   # 編成順ではフォフォが左
    _in_action(ctx, caster, lambda: ctx.advance_action(huohuo, 1.0))   # 先に0
    _in_action(ctx, caster, lambda: ctx.immediate_action(saber))       # 後から0

    actor, _ = pick_actor(ctx, ctx.party, 0.0, 1_000.0)
    assert actor is saber
    actor, _ = pick_actor(ctx, ctx.party, 0.0, 1_000.0)
    assert actor is huohuo


def test_natural_tie_goes_left_first():
    left, right = _ally("Left"), _ally("Right")
    ctx = _ctx(left, right)
    actor, elapsed = pick_actor(ctx, ctx.party, 0.0, 1_000.0)
    assert actor is left and elapsed == 100.0
    actor, _ = pick_actor(ctx, ctx.party, elapsed, 1_000.0)
    assert actor is right


def test_unit_ready_earlier_by_time_yields_to_unit_advanced_later():
    """時間経過で0になって待っている者より、その後の行動で0になった者が先。"""
    waiting, advanced, other = _ally("Waiting"), _ally("Advanced"), _ally("Other", spd=50)
    ctx = _ctx(waiting, advanced, other)
    advanced.action_point = -10_000.0          # 自然には当分来ない
    actor, _ = pick_actor(ctx, ctx.party, 0.0, 1_000.0)
    assert actor is waiting                     # 100 AV で Waiting が動く
    waiting.action_point = AP_THRESHOLD         # 同時刻にもう一度並んだとする
    ctx.mark_ready(waiting, 0.0)
    _in_action(ctx, other, lambda: ctx.advance_action(advanced, 2.0))
    actor, _ = pick_actor(ctx, ctx.party, 100.0, 1_000.0)
    assert actor is advanced


def test_delay_below_threshold_clears_the_record():
    unit, caster = _ally("Unit"), _ally("Caster")
    ctx = _ctx(unit, caster)
    _in_action(ctx, caster, lambda: ctx.advance_action(unit, 1.0))
    assert unit.ready_mark is not None
    _in_action(ctx, caster, lambda: ctx.delay_action(unit, 0.1))
    assert unit.ready_mark is None


def main():
    tests = [
        test_same_timing_smaller_remaining_goes_first_regardless_of_slot,
        test_later_timing_goes_first,
        test_natural_tie_goes_left_first,
        test_unit_ready_earlier_by_time_yields_to_unit_advanced_later,
        test_delay_below_threshold_clears_the_record,
    ]
    for test in tests:
        test()
        print(f"  ✓ {test.__name__}")
    print(f"全{len(tests)}件通過")


if __name__ == "__main__":
    main()
