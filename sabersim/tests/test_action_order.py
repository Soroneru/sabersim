"""行動順の前倒し・遅延に関するエンジン契約を検証する。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

import math

from core.context import BattleContext
from core.entities import Character, Countdown, Enemy, Party
from core.simulation import pick_actor
from core.stats import EnemyStats


def _context(*members, enemies=(), countdowns=()):
    ctx = BattleContext(Party(list(members)), list(enemies), [])
    ctx.countdowns = list(countdowns)
    return ctx


def test_delay_allows_negative_action_point():
    unit = Character("probe")
    unit.action_point = 1_000.0
    ctx = _context(unit)

    ctx.delay_action(unit, 0.25)

    assert unit.action_point == -1_500.0


def test_repeated_delay_accumulates_below_zero():
    unit = Character("probe")
    unit.action_point = 1_000.0
    ctx = _context(unit)

    ctx.delay_action(unit, 0.25)
    ctx.delay_action(unit, 0.15)

    assert unit.action_point == -3_000.0


def test_negative_action_point_extends_time_to_act():
    enemy = Enemy("probe", spd=100.0, hp=1.0, max_hp=1.0)
    enemy.action_point = -1_500.0
    ctx = _context(enemies=(enemy,))

    actor, elapsed = pick_actor(ctx, ctx.party, elapsed=0.0, max_time=200.0)

    assert actor is enemy
    assert math.isclose(elapsed, 115.0)
    # pick_actor は選んだ手番をその場で消費する。
    assert math.isclose(enemy.action_point, 0.0)


def test_weakness_break_delay_can_cross_zero():
    attacker = Character("attacker", element="physical")
    enemy = Enemy(
        "target",
        spd=100.0,
        hp=1.0,
        max_hp=1.0,
        stats=EnemyStats(max_toughness=10.0, weaknesses=("physical",)),
    )
    enemy.action_point = 1_000.0
    ctx = _context(attacker, enemies=(enemy,))

    ctx.reduce_toughness(enemy, 10.0, attacker)

    assert enemy.broken
    assert enemy.action_point == -1_500.0


def test_countdown_delay_can_cross_zero():
    countdown = Countdown("probe", spd=70.0, on_expire=lambda *_: None)
    countdown.action_point = 1_000.0
    ctx = _context(countdowns=(countdown,))

    ctx.delay_action(countdown, 0.15)

    assert countdown.action_point == -500.0


def main():
    tests = [
        test_delay_allows_negative_action_point,
        test_repeated_delay_accumulates_below_zero,
        test_negative_action_point_extends_time_to_act,
        test_weakness_break_delay_can_cross_zero,
        test_countdown_delay_can_cross_zero,
    ]
    for test in tests:
        test()
        print(f"  ✓ {test.__name__}")
    print(f"全{len(tests)}件通過")


if __name__ == "__main__":
    main()
